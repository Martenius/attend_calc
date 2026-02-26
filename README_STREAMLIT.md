Deploying to share.streamlit.io
=================================

Prerequisites
- Repository must contain: `calculate_web.py`, `requirements.txt`. `test.csv` is optional.

Quick local test
- Create a virtualenv and install deps:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
streamlit run calculate_web.py
```

Deploy to Streamlit Community Cloud (share.streamlit.io)
1. Push your repository to GitHub (branch `main` or any branch you prefer):

```bash
git add calculate_web.py requirements.txt
git commit -m "Add Streamlit app"
git push origin main
```

2. Go to https://share.streamlit.io, sign in with GitHub, click "New app".
3. Select the GitHub repo `Martenius/attend_calc`, choose the branch (e.g. `main`) and set the file to `calculate_web.py`.
4. Click "Deploy". Streamlit will install `requirements.txt` and launch the app.

Notes and troubleshooting
- If datetimes are parsed as malformed, ensure your CSV `datetime` column uses the format `dd.MM.yyyy HH:mm`.
- Use the repository `test.csv` via the checkbox in the app for a quick demo.
- If install fails on Streamlit Cloud, check package versions in `requirements.txt` or pin them more strictly.