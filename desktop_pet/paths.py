"""User data lives independently of replaceable application binaries."""
import os
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing


def user_data_home():
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local' / 'share')) / 'XiaoXi' / 'data'


def migrate_legacy_data(destination, candidates):
    destination = Path(destination)
    if (destination / 'companion.sqlite3').exists():
        return None
    for candidate in candidates:
        source = Path(candidate)
        database = source / 'companion.sqlite3'
        if source.resolve() == destination.resolve() or not database.exists():
            continue
        destination.mkdir(parents=True, exist_ok=True)
        # SQLite backup also handles an old installation that is still running.
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as old:
            with closing(sqlite3.connect(destination / 'companion.sqlite3')) as new:
                old.backup(new)
        for file in source.glob('*.json'):
            if not (destination / file.name).exists():
                shutil.copy2(file, destination / file.name)
        return source
    return None
