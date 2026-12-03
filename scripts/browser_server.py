"""Isolated browser-verification server with a deterministic check-in window."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'vendor'))

from app import create_app
from db import local_now

database = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / '_work' / 'browser' / 'library.db'
application = create_app(database)
application.config['TEST_NOW'] = local_now().replace(hour=11, minute=50, second=0)
application.run(host='127.0.0.1', port=5004, debug=False, threaded=True, use_reloader=False)
