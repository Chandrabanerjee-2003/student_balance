"""Launch the Streamlit app.  Run:  python run_app.py

Limits numpy/OpenBLAS to one thread *before* numpy is imported. By default
OpenBLAS starts one thread per CPU core, each with its own memory buffer, which
fails with "OpenBLAS error: Memory allocation still failed" when RAM is low.
This app's math is tiny, so one thread loses nothing.

It also starts the phone-reminder checker (notify.py) in the background.
"""
import os
import sys
from pathlib import Path

for var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, "1")

os.chdir(Path(__file__).resolve().parent)  # budget.db and .env live here

from streamlit.web import cli as stcli  # noqa: E402  (must come after the env vars)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import notify  # noqa: E402

# Phone reminders run in the background while the app is open (see notify.py).
notify.start_background(os.getenv("BUDGET_DB", "budget.db"))

sys.argv = ["streamlit", "run", "app.py", *sys.argv[1:]]
sys.exit(stcli.main())
