import os

# Importing api.app builds the app uvicorn serves, which opens SUFUF_DB
# (./sufuf.db by default). The tests make their own databases, so give that
# one an in-memory database: nothing is written to disk, and a sufuf.db left
# in the working directory is never touched.
os.environ["SUFUF_DB"] = ":memory:"
