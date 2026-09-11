from playerctl_web.server import app
from playerctl_web import logutil

if __name__ == "__main__":
    logutil.configure_logging()
    app.run(host="0.0.0.0", port=5000)
