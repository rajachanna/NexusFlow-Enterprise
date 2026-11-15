"""Local administration commands. All writes require filesystem access."""
import argparse
import json
import os

from .config import Settings
from .security import issue_key
from .store import Store


def main(argv=None):
    parser=argparse.ArgumentParser(prog="nexusflow",description="Auditable workflow automation foundation")
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("serve",help="Start FastAPI dashboard and API")
    init=sub.add_parser("tenant-create",help="Create a tenant and output a one-time admin token")
    init.add_argument("--name",required=True)
    args=parser.parse_args(argv)
    settings=Settings.from_env()
    if args.command=="serve":
        import uvicorn
        from .api import create_app
        app=create_app(settings)
        uvicorn.run(app,host=os.getenv("NF_HOST","127.0.0.1"),port=int(os.getenv("NF_PORT","8080")),proxy_headers=False)
    else:
        store=Store(settings.db_path)
        key=issue_key()
        tenant=store.create_tenant(args.name,key)
        print("Tenant:",tenant)
        print("ADMIN_API_KEY (save now; shown once):",key)


if __name__=="__main__":
    main()
