import os

# One maths thread per worker: faster for many small jobs, and saves about 400 MB per process.
# This has to be set before numpy is first loaded.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
