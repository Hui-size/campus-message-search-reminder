"""Run the compiled Vue app and FastAPI on one ephemeral loopback port."""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'backend'))
from app.main import app

dist = Path(sys.argv[1]) if len(sys.argv)>1 else root / 'frontend/dist'
app.mount('/', StaticFiles(directory=dist, html=True))
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    server=uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    worker=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
    worker.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        env=dict(os.environ, SMOKE_URL=f'http://127.0.0.1:{sock.getsockname()[1]}')
        subprocess.run(['node','tests/smoke.mjs'],cwd=root/'frontend',env=env,check=True,timeout=45)
    finally:
        server.should_exit=True
        worker.join(5)
