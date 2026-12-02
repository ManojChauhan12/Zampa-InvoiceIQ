"""Optional root entry point: streamlit run app.py."""
from pathlib import Path
from runpy import run_path

run_path(str(Path(__file__).with_name('frontend') / 'app.py'), run_name='__main__')
