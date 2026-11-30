from .config import Config
from .web import serve

if __name__ == "__main__":
    cfg = Config.from_env()
    srv = serve(cfg)
    print("Panel admin berjalan di %s:%d" % (cfg.bind, srv.server_address[1]), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
