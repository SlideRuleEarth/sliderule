import sys
import json
import argparse
from pathlib import Path
from sliderule import sliderule
from .database import Database

#########################################
# Tool
#########################################

class Tool:

    # Constructor
    def __init__(self, args):
        self.args = args
        self.database = Database(args.database)
        self.session = sliderule.create_session(domain=args.domain)

    # status
    def status(self):
        job_id = self.args.job_id or self.database.last_job_id
        if not job_id: raise RuntimeError("Missing job id")
        response = self.session.gateway_request("status", subdomain="ams", data={"job_id": job_id})
        if response and "id" in response:
            self.database.add_job(response["id"], response)
        return response

    # logs
    def logs(self):
        job_id = self.args.job_id or self.database.last_job_id
        if not job_id: raise RuntimeError("Missing job id")
        response = self.session.gateway_request("logs", subdomain="ams", data={"job_id": job_id, "tail": self.args.tail})
        if not response or "logs" not in response:
            return response # error is printed by main
        print(response["logs"], end="")
        if response["truncated"]:
            print(f'Logs truncated to fit in the response; showing the {"last" if self.args.tail else "first"} part', file=sys.stderr)

    # jobs
    def jobs(self):
        return self.session.gateway_request("jobs", subdomain="ams", data={})

    # info
    def info(self):
        return self.session.gateway_request("info", subdomain="ams", data={})

    # manifest
    def manifest(self):
        return self.session.gateway_request("build_manifest", subdomain="ams", data={})

    # generate_atl03
    def generate_atl03(self):
        return self.session.gateway_request("generate_atl03", subdomain="ams", data={"csv_file": self.args.csv_file})

    # generate_atl13
    def generate_atl13(self):
        return self.session.gateway_request("generate_atl13", subdomain="ams", data={
            "shapefile": self.args.shapefile,
            "mappings": self.args.mappings,
            "granules": self.args.granules
        })

    # generate_atl24
    def generate_atl24(self):
        return self.session.gateway_request("generate_atl24", subdomain="ams", data={"csv_file": self.args.csv_file})

    # generate_casals1b
    def generate_casals1b(self):
        return self.session.gateway_request("generate_casals1b", subdomain="ams", data={"csv_file": self.args.csv_file})

    # generate_is2gt
    def generate_is2gt(self):
        return self.session.gateway_request("generate_is2gt", subdomain="ams", data={"csv_file": self.args.csv_file})

    # generate_3dep
    def generate_3dep(self):
        return self.session.gateway_request("generate_3dep", subdomain="ams", data={})

    # Authenticate
    def authenticate(self):
        return self.session.authenticate(force_login=True)

    # Finish
    def finish(self):
        if not self.args.ro:
            # save database
            self.database.write()

#########################################
# Main
#########################################

def main():

    # command line arguments
    parser = argparse.ArgumentParser(prog="sliderule-ams", description="""SlideRule Asset Metadata Service""")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # options shared by every subcommand; parents= lets them appear after the command name
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--domain',         type=str,               default="slideruleearth.io")
    common.add_argument('--database',       type=Path,              default=Path.home() / ".cache" / "sliderule" / "ams_database.json")
    common.add_argument('--timezone',       type=str,               default="America/New_York")

    # status
    status = subparsers.add_parser("status", parents=[common], help="status a specific job")
    status.add_argument('--job_id',         type=str,               default=None)
    status.set_defaults(func=Tool.status, ro=False)

    # logs
    logs = subparsers.add_parser("logs", parents=[common], help="show the logs of a specific job")
    logs.add_argument('--job_id',           type=str,               default=None)
    logs.add_argument('--tail',             action='store_true',    help="if the logs are truncated, show the end instead of the start")
    logs.set_defaults(func=Tool.logs, ro=True)

    # jobs
    jobs = subparsers.add_parser("jobs", parents=[common], help="list the active jobs")
    jobs.set_defaults(func=Tool.jobs, ro=True)

    # info
    info = subparsers.add_parser("info", parents=[common], help="show the environment version and manifest")
    info.set_defaults(func=Tool.info, ro=True)

    # manifest
    manifest = subparsers.add_parser("manifest", parents=[common], help="build and update the manifest")
    manifest.set_defaults(func=Tool.manifest, ro=False)

    # atl03
    atl03 = subparsers.add_parser("atl03", parents=[common], help="update atl03 product")
    atl03.add_argument('--csv_file',        type=str,               required=True) # conus_perbeam_corrections_draft2.csv
    atl03.set_defaults(func=Tool.generate_atl03, ro=False)

    # atl13
    atl13 = subparsers.add_parser("atl13", parents=[common], help="update atl13 product")
    atl13.add_argument('--shapefile',       type=str,               default="ATL13_Inland_Water_Body_Mask_v3_20191220.shp")
    atl13.add_argument('--mappings',        type=str,               default="atl13_mappings.json")
    atl13.add_argument('--granules',        type=str,               default="atl13_granules.csv")
    atl13.set_defaults(func=Tool.generate_atl13, ro=False)

    # atl24
    atl24 = subparsers.add_parser("atl24", parents=[common], help="update atl24 product")
    atl24.add_argument('--csv_file',        type=str,               default="atl24_v3_granule_collection.csv")
    atl24.set_defaults(func=Tool.generate_atl24, ro=False)

    # casals1b
    casals1b = subparsers.add_parser("casals1b", parents=[common], help="update casals1b product")
    casals1b.add_argument('--csv_file',     type=str,               default="casals1b_collection.csv")
    casals1b.set_defaults(func=Tool.generate_casals1b, ro=False)

    # is2gt
    is2gt = subparsers.add_parser("is2gt", parents=[common], help="update is2gt product")
    is2gt.add_argument('--csv_file',        type=str,               default=None) # is2gt_initial_input.csv
    is2gt.set_defaults(func=Tool.generate_is2gt, ro=False)

    # 3dep
    usgs3dep = subparsers.add_parser("usgs3dep", parents=[common], help="update 3dep product")
    usgs3dep.set_defaults(func=Tool.generate_3dep, ro=False)

    # authenticate
    authenticate = subparsers.add_parser("authenticate", parents=[common], help="force re-authentication of user account")
    authenticate.set_defaults(func=Tool.authenticate, ro=True)

    # parse command line
    args = parser.parse_args()

    # create tool
    tool = Tool(args)

    # route command
    exit_status = 0
    try:
        result = args.func(tool)
        if result:
            print(f'{json.dumps(result, indent=2)}')
            if "job_id" in result:
                tool.database.set_last_job(result["job_id"])
    except Exception as e:
        print(f"Unhandled error: {e}", file=sys.stderr)
        exit_status = 1
    finally:
        tool.finish()

    # return back to caller
    sys.exit(exit_status)

# running via direct invocation
if __name__ == "__main__": main()
