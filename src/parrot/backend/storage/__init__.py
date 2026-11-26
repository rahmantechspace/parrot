"""Everything Parrot keeps on disk, in one place.

    files.py       reading and safely replacing a JSON file (every JSON file goes through here)
    json_store.py  a JSON file as a thread-safe dictionary with defaults (settings, styles, dictionary)
    database.py    the SQLite database: opening it and bringing its tables up to date
    history.py     what Parrot typed and answered (a table in the database)

What goes where: things that grow and are searched live in the database; small things a person may want to
read or repair by hand (settings, styles, the dictionary) stay JSON files. API keys are not here: see
`parrot/secrets.py`.
"""
