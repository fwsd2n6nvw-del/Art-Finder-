# Artfinder v.005

Flat GitHub upload version. No folders required.

Upload these files directly into the root of your GitHub repository:

- `app.py`
- `index.html`
- `config.json`
- `leads.json`
- `requirements.txt`
- `README.md`

## What it does

Open the app, choose an artist, and click **Run Search**. It searches live auction-house, gallery, and public listings, then returns qualified/review leads.

## Important

GitHub Pages cannot run the Python backend. GitHub can store the code, but the live search needs a Python/Flask host such as Render, Railway, Replit, or your local computer.

## Local setup

```bash
pip install -r requirements.txt
export SERPAPI_KEY="YOUR_SERPAPI_KEY"
python app.py
```

Then open:

```text
http://127.0.0.1:8787
```

## Rules

- Unique paintings, drawings, and works on paper/canvas only.
- Jackson Pollock requires Thaw/O’Connor.
- Georgia O’Keeffe requires Lynes.
- Rejects prints, editions, multiples, posters, reproductions, books/catalogues, “after,” “style of,” and “attributed to.”
