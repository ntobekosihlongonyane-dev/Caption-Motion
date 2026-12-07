import threading
import webbrowser
import urllib.request
import uvicorn

if __name__ == '__main__':
    try:
        with urllib.request.urlopen('http://127.0.0.1:8765/api/projects', timeout=1) as response:
            running = response.status == 200
    except Exception:
        running = False
    if running:
        webbrowser.open('http://127.0.0.1:8765')
        raise SystemExit(0)
    threading.Timer(1.5, lambda: webbrowser.open('http://127.0.0.1:8765')).start()
    uvicorn.run('app.main:app', host='127.0.0.1', port=8765)
