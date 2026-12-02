import sys
import time
from collections import defaultdict
from pymongo import MongoClient

args = sys.argv[1:]
uri = args.pop(0) if args and args[0].startswith("mongodb") else "mongodb://localhost:27017"
db = MongoClient(uri).get_default_database("eurovision")

# column order in Q6; simple is last because it's the "none of the others" type
TYPES = ["reply", "retweet", "quote", "simple"]

# ---------------------------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------------------------
def run(pipeline):
    """

    Run an aggregation on tweets and return the results as a list.

    """
    # allowDiskUse lets big $group/$sort stages spill to disk instead of failing at the 100MB limit
    return list(db.tweets.aggregate(pipeline, allowDiskUse=True))


def explain(pipeline):
    """

    Return how MongoDB ran a pipeline (plan stages and how much it read) as a one-row table.

    """
    out = db.command("explain", {"aggregate": "tweets", "pipeline": pipeline, "cursor": {}}, verbosity="executionStats")
    # the plan sits at the top level or inside the first $cursor stage, depending on the query
    first = out["stages"][0]["$cursor"] if "stages" in out else out
    plan = first["queryPlanner"]["winningPlan"]
    plan = plan.get("queryPlan", plan)  # newer servers wrap the plan one level deeper
    stages = []
    while plan:
        stages.append(plan["stage"] + (f' ({plan["indexName"]})' if "indexName" in plan else ""))
        plan = plan.get("inputStage")
    stats = first["executionStats"]
    columns = ["plan (read right to left)", "keys read", "docs read", "ms"]
    rows = [[" <- ".join(stages), stats["totalKeysExamined"], stats["totalDocsExamined"], stats["executionTimeMillis"]]]
    return columns, rows


def who(user):
    """

    Format a user as 'Name (@screen_name)'.

    """
    return f'{user["name"]} (@{user["screen_name"]})'

# ---------------------------------------------------------------------------------------------
# Queries: each one returns (columns, rows) so the web page and the command line can both show it
# ---------------------------------------------------------------------------------------------
def q1(show_plan=False):
    """

    Q1: blcklcfr's reply threads in posting order.

    """
    pipeline = [
        {"$match": {"user.screen_name": "blcklcfr"}},
        # walk down the reply tree: replies to the tweet, replies to those, and so on
        {"$graphLookup": {"from": "tweets", "startWith": "$_id", "connectFromField": "_id",
                          "connectToField": "in_reply_to_status_id", "as": "replies"}},
        # drop standalone tweets: keep only ones that are a reply or got replies
        {"$match": {"$or": [{"in_reply_to_status_id": {"$ne": None}}, {"replies.0": {"$exists": True}}]}},
        {"$project": {"thread": {"$concatArrays": [[{
            "_id": "$_id", "text": "$text", "created_at": "$created_at",
            "in_reply_to_status_id": "$in_reply_to_status_id", "user": "$user"}], "$replies"]}}},
        {"$unwind": "$thread"},
        # a reply to his own tweet shows up twice (as his tweet and as a reply), keep one copy
        {"$group": {"_id": "$thread._id", "t": {"$first": "$thread"}}},
        {"$sort": {"t.created_at": 1}},
    ]
    if show_plan:
        return explain(pipeline)
    columns = ["time", "tweet id", "in reply to", "user", "tweet"]
    rows = []
    for r in run(pipeline):
        t = r["t"]
        reply_to = t["in_reply_to_status_id"]
        # ids as text: they are labels, not amounts, so they shouldn't be lined up like numbers
        rows.append([t["created_at"], str(t["_id"]), str(reply_to) if reply_to else "", who(t["user"]), t["text"]])
    return columns, rows


def q2(show_plan=False):
    """

    Q2: the country with the most tweets.

    """
    pipeline = [
        {"$match": {"country": {"$ne": None}}},  # most tweets have no place, the index skips them
        {"$group": {"_id": "$country", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 1},
    ]
    if show_plan:
        return explain(pipeline)
    return ["country", "tweets"], [[r["_id"], r["count"]] for r in run(pipeline)]


def q3(show_plan=False):
    """

    Q3: the user who posted the most tweets.

    """
    pipeline = [
        # group by id, not screen_name, because users can change their screen name
        {"$group": {"_id": "$user.id", "name": {"$first": "$user.name"}, "screen_name": {"$first": "$user.screen_name"}, "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 1},
    ]
    if show_plan:
        return explain(pipeline)
    return ["user", "tweets"], [[who(r), r["count"]] for r in run(pipeline)]


def q4(show_plan=False):
    """

    Q4: the top 100 hashtags and their tweet counts.

    """
    pipeline = [
        {"$unwind": "$hashtags"},  # hashtags were deduplicated on load, so each tweet counts once per tag
        {"$group": {"_id": "$hashtags", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 100},
    ]
    if show_plan:
        return explain(pipeline)
    return ["rank", "hashtag", "tweets"], [[i, "#" + r["_id"], r["count"]] for i, r in enumerate(run(pipeline), 1)]


def q5(show_plan=False):
    """

    Q5: every trio of users who have all replied to each other.

    """
    if show_plan:
        return ["note"], [["Q5 is Python code, not one pipeline: it reads every reply with a full scan"]]
    replied = set()
    for t in db.tweets.find({"in_reply_to_user_id": {"$ne": None}}, {"user.id": 1, "in_reply_to_user_id": 1}):
        a, b = t["user"]["id"], t["in_reply_to_user_id"]
        if a != b:  # replying to yourself doesn't count
            replied.add((a, b))

    # friends[a] = users that a replied to and who also replied to a
    friends = defaultdict(set)
    for a, b in replied:
        if (b, a) in replied:
            friends[a].add(b)

    # only check c among the shared friends of a and b, instead of every possible trio
    trios = []
    for a in friends:
        for b in friends[a]:
            if b > a:
                for c in friends[a] & friends[b]:
                    if c > b:  # a < b < c so each trio is listed once
                        trios.append((a, b, c))

    rows = []
    for trio in trios:
        rows.append([who(db.tweets.find_one({"user.id": u}, {"user": 1})["user"]) for u in trio])
    return ["user A", "user B", "user C"], rows


def q6(show_plan=False):
    """

    Q6: the tweet type percentages for each verified user.

    """
    # one $sum per type means a type the user never used still shows up as 0%
    counts = {k: {"$sum": {"$cond": [{"$eq": ["$type", k]}, 1, 0]}} for k in TYPES}
    pcts = {k: {"$round": [{"$multiply": [100, {"$divide": [f"${k}", "$total"]}]}, 1]} for k in TYPES}
    pipeline = [
        {"$match": {"user.verified": True}},
        {"$group": {"_id": "$user.id", "name": {"$first": "$user.name"},
                    "screen_name": {"$first": "$user.screen_name"}, "total": {"$sum": 1}, **counts}},
        {"$project": {"name": 1, "screen_name": 1, "total": 1, **pcts}},
        {"$sort": {"total": -1}},
    ]
    if show_plan:
        return explain(pipeline)
    columns = ["user", "total"] + [f"{k} %" for k in TYPES]
    rows = [[who(r), r["total"]] + [r[k] for k in TYPES] for r in run(pipeline)]
    return columns, rows


QUERIES = {"1": q1, "2": q2, "3": q3, "4": q4, "5": q5, "6": q6}
TITLES = {
    "1": "Thread of tweets by blcklcfr",
    "2": "Country with the most tweets",
    "3": "User with the most tweets",
    "4": "Top 100 hashtags",
    "5": "Groups of 3 users who all replied to each other",
    "6": "Tweet type percentages for verified users",
}
# shown on the web page above each result
DESCRIPTIONS = {
    "1": "Every tweet in blcklcfr's reply threads (their tweets, replies to them, replies to those, and so on), "
         "oldest first. Tweets that are not a reply and got no replies are left out.",
    "2": "Counts tweets per country (from the tweet's place) and shows the top one. "
         "Most tweets have no place, so they are skipped.",
    "3": "Counts tweets per user (by user id, since screen names can change) and shows the top one.",
    "4": "How many tweets used each hashtag, top 100. A tweet with several hashtags counts once for each. "
         "Hashtags are lower-cased, so #Eurovision and #eurovision are the same.",
    "5": "Three users A, B, C where every pair replied to each other in both directions: "
         "A and B replied to each other, A and C did, and B and C did. Replying to yourself doesn't count.",
    "6": "For each verified (blue checkmark) user, what share of their tweets is each type. "
         "Reply: answers another tweet. Retweet: shares a tweet unchanged. "
         "Quote: shares a tweet with their own comment. Simple: a plain tweet, none of the others. "
         "Each row adds up to 100%.",
}
PLAN_HELP = ("Read the plan right to left. IXSCAN means MongoDB used an index to jump to matching tweets; "
             "COLLSCAN means it read every tweet. FETCH opens the matching tweets, and PROJECTION_COVERED means "
             "the index alone answered the query, without opening any tweet.")


def run_query(n, show_plan):
    """

    Run one query by number and return (columns, rows, seconds it took).

    """
    start = time.time()
    columns, rows = QUERIES[n](show_plan)
    return columns, rows, time.time() - start
