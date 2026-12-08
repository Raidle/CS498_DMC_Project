# CS498 DMC Project Stage 3

Loads the 2018 Eurovision tweets (Kaggle, files 3–10) into one MongoDB `tweets` collection and runs the six analysis queries
from a small web page. Everything (MongoDB, the loader, the web page) runs on the GCP VM `eurovision-tweets` (zone `us-central1-a`).
MongoDB and the web page only listen inside the VM; we reach the page through an SSH tunnel.

Repo: https://github.com/Raidle/CS498_DMC_Project

## What changed from the Stage 2 design

The data model and indexes are the same. The loader now reads `extended_tweet`, so long tweets keep their full text and
all their hashtags. Q5 only checks users two people have in common instead of every possible trio, so it finishes on the
full data. Q6 shows 0% for tweet types a user never posted, Q1 shows only tweets that are part of a thread,
and all six queries are in Python behind a Flask page that can also show each query's plan.

## Connect to the VM

**Owner, once per teammate:** GCP Console → IAM & Admin → IAM → Grant access → their Google email, with roles
**Compute Instance Admin (v1)** and **Service Account User**.

**Each teammate, on your own laptop** (install the gcloud CLI first: https://cloud.google.com/sdk/docs/install):

```bash
gcloud auth login
gcloud config set project <project-id>
```

Then connect. This logs you into the VM **and** opens the tunnel to the web page, so it's the one command you need:

```bash
gcloud compute ssh eurovision-tweets --zone us-central1-a -- -L 8000:localhost:8000
```

While this window is open, http://localhost:8000 on your laptop shows the web page running on the VM.
Closing the window or typing `exit` closes the tunnel too.

Run `gcloud` commands on your laptop, not inside the VM. Inside the VM they fail with "insufficient authentication scopes".

Each of us gets our own Linux user on the VM. The database is shared, but home folders are private,
so each of us clones the repo into our own `~/project` (see below).

## Set up the VM from scratch

VM: e2-standard-2, Ubuntu 24.04, 50 GB disk. On the VM, install MongoDB:

```bash
# check MongoDB's "Install on Ubuntu" page if the version below is outdated
sudo apt-get update && sudo apt-get install -y gnupg curl git python3-venv unzip tmux
curl -fsSL https://www.mongodb.org/static/pgp/server-8.0.asc | sudo gpg -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu noble/mongodb-org/8.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt-get update && sudo apt-get install -y mongodb-org
sudo systemctl enable --now mongod
```

Clone the code (each teammate does this once, under their own user). For a private repo, git asks for your
GitHub username and a personal access token (GitHub → Settings → Developer settings → Personal access tokens),
not your password.

```bash
git clone https://github.com/Raidle/CS498_DMC_Project.git ~/project
```

The Kaggle token isn't in the repo, so copy it up from your laptop (kaggle.com → Settings → API → Create New Token).
It is a password: never commit it or put it in the code PDF.

```bash
gcloud compute scp kaggle.json eurovision-tweets:~/ --zone us-central1-a
```

Back on the VM, install the Python packages and download the data (data only needs downloading once):

```bash
cd ~/project
python3 -m venv venv && source venv/bin/activate
pip install pymongo flask kaggle six        # the kaggle CLI crashes without six
mkdir -p ~/.kaggle && mv ~/kaggle.json ~/.kaggle/ && chmod 600 ~/.kaggle/kaggle.json

mkdir -p data && cd data
for i in 3 4 5 6 7 8 9 10; do
  kaggle datasets download -d patrickjoan/twitter-data-from-2018-eurovision-final -f Eurovision$i.json
done
unzip -o '*.zip'
ls -lh                                      # Eurovision3.json ... Eurovision10.json, about 6.6 GB
```

## Data cleaning

`loader.py` cleans each line before inserting it:

- Skips lines that aren't tweets (the files have 74,189 `{"limit": ...}` notices from Twitter's API) and broken JSON.
- Uses the tweet id as `_id`, so a tweet that appears twice (459 in files 3–10) is stored once.
- Keeps only the fields the queries need: id, date, text, 4 user fields (id, name, screen_name, verified),
  the two reply ids, hashtags and country. Everything else (media, follower counts, profile images, ...) is dropped.
- Reads `extended_tweet` for tweets over 140 characters, so they keep their full text and all hashtags.
  For retweets, hashtags come from the original tweet.
- Lower-cases hashtags and removes repeats, so #Eurovision and #eurovision count as one.
- Moves `place.country` to a top-level `country` field (null if the tweet has no place).
- Turns `created_at` into a real date so Q1 can sort by time.
- Adds a `type` field: retweet, quote, reply or simple (none of the others).

Result: 1,217,020 tweets loaded out of 1,217,479 tweet records (99.96%; the rest are duplicates).

## Load the data

On the VM, inside tmux (the full load takes a while):

```bash
tmux new -s load
cd ~/project && source venv/bin/activate
time python3 loader.py data/Eurovision{3..10}.json
```

Ctrl+B then D leaves it running; `tmux attach -t load` goes back to it.
Re-running a file is safe: tweets that are already loaded are skipped.
To test without touching the real database, put a database name in the URI:
`python3 loader.py mongodb://localhost:27017/eurovision_test data/Eurovision3.json`

Check what got loaded:

```bash
mongosh eurovision --eval 'db.tweets.countDocuments()'
mongosh eurovision --eval 'db.stats(1024*1024)'      # sizes in MB
```

## Use the web page

1. Connect with the tunnel command from [Connect to the VM](#connect-to-the-vm).

2. In that window (now on the VM), start the app inside tmux so it keeps running after you disconnect:

   ```bash
   tmux new -s app             # or: tmux attach -t app, if it's already there
   cd ~/project && source venv/bin/activate
   python3 app.py
   ```

   Ctrl+B then D detaches and leaves it running; don't type `exit`, that closes the tunnel.
   Only one copy can use port 8000; if it's already running, skip this step.

3. Open http://localhost:8000. Click a query; tick the box to see its query plan instead.

After changing code: push from your laptop, then on the VM pull it and restart the app
(Flask only picks up changes when it restarts):

```bash
cd ~/project && git pull
tmux attach -t app          # then Ctrl+C, python3 app.py, Ctrl+B then D
```

**If the page doesn't load:** "connection refused" in the browser means the tunnel window is closed, so reconnect.
An empty page plus `connect failed: Connection refused` in the tunnel window means `app.py` isn't running on the VM, so do step 2.

## Running each query

Each button on the page runs one function in `queries.py`. The result shows as a table, with the row count
and run time. With "Show the query plan" ticked, the same button shows MongoDB's `explain()` output instead.

| Button | Function | What it returns |
|---|---|---|
| Q1 Thread of tweets by blcklcfr | `q1` | Every tweet in blcklcfr's reply threads, oldest first |
| Q2 Country with the most tweets | `q2` | The top country and its tweet count |
| Q3 User with the most tweets | `q3` | The top user (grouped by user id) and their tweet count |
| Q4 Top 100 hashtags | `q4` | The 100 most used hashtags with counts |
| Q5 Groups of 3 users who all replied to each other | `q5` | Every group of 3 users where each pair replied to each other |
| Q6 Tweet type percentages for verified users | `q6` | For each verified user: total tweets and % reply, retweet, quote, simple |

You can also open a query directly: http://localhost:8000/?q=4 runs Q4, and http://localhost:8000/?q=4&plan=1 shows its plan.

## Run locally instead

With MongoDB running on your laptop: `pip install pymongo flask`, then `python3 loader.py Eurovision3.json`
and `python3 app.py`, and open http://localhost:8000 (port 8000 because macOS AirPlay uses 5000).
