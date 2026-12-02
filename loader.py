import json
import sys
from datetime import datetime
from pymongo import MongoClient
from pymongo.errors import BulkWriteError

args = sys.argv[1:]
uri = args.pop(0) if args and args[0].startswith("mongodb") else "mongodb://localhost:27017"

db = MongoClient(uri).get_default_database("eurovision")


def full(t):
    # tweets over 140 chars cut off text and hashtags; the full version is in extended_tweet
    return t.get("extended_tweet", t)


def clean(t):
    if "id" not in t:  # skip non-tweet lines like {"delete": ...}
        return None
    if "retweeted_status" in t:
        kind = "retweet"
    elif t.get("is_quote_status"):
        kind = "quote"
    elif t.get("in_reply_to_status_id"):
        kind = "reply"
    else:
        kind = "simple"
    src = t.get("retweeted_status", t)  # retweet text is cut off, so take hashtags from the original
    tags = {h["text"].lower() for h in full(src)["entities"]["hashtags"]}
    place = t.get("place") or {}
    return {
        "_id": t["id"],
        "created_at": datetime.strptime(t["created_at"], "%a %b %d %H:%M:%S %z %Y"),
        "text": full(t).get("full_text", t["text"]),
        "user": {k: t["user"][k] for k in ("id", "name", "screen_name", "verified")},
        "in_reply_to_status_id": t.get("in_reply_to_status_id"),
        "in_reply_to_user_id": t.get("in_reply_to_user_id"),
        "hashtags": list(tags),
        "country": place.get("country"),
        "type": kind,
    }


def insert(batch):
    try:
        db.tweets.insert_many(batch, ordered=False)
    except BulkWriteError:
        pass  # duplicate tweet ids are skipped, so re-running a file is safe


for path in args:
    batch = []
    for line in open(path, encoding="utf-8"):
        try:
            doc = clean(json.loads(line))
        except json.JSONDecodeError:
            continue  # skip broken lines
        if doc:
            batch.append(doc)
        if len(batch) == 1000:
            insert(batch)
            batch = []
    if batch:
        insert(batch)
    print(path, "done, tweets so far:", db.tweets.count_documents({}))

# indexes are built after loading because building them once is faster than updating them per insert
db.tweets.create_index("user.screen_name")
db.tweets.create_index("in_reply_to_status_id")
db.tweets.create_index("user.id")
db.tweets.create_index("country")
db.tweets.create_index("user.verified")
print("tweets loaded:", db.tweets.count_documents({}))
