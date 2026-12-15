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
        return self.session.gateway_request("status", subdomain="ams", data={"job_id": self.args.job_id})

    # jobs
    def jobs(self):
        return self.session.gateway_request("jobs", subdomain="ams", data={})

    # manifest
    def manifest(self):
        return self.session.gateway_request("build_manifest", subdomain="ams", data={})

    # generate_atl03
    def generate_atl03(self):
        return self.session.gateway_request("generate_atl03", subdomain="ams", data={"csv_file": self.args.csv_file})

    # generate_atl13
    def generate_atl13(self):
        return self.session.gateway_request("generate_atl13", subdomain="ams", data={})

    # generate_atl24
    def generate_atl24(self):
        return self.session.gateway_request("generate_atl24", subdomain="ams", data={})

    # generate_casals1b
    def generate_casals1b(self):
        return self.session.gateway_request("generate_casals1b", subdomain="ams", data={})

    # generate_is2gt
    def generate_is2gt(self):
        return self.session.gateway_request("generate_is2gt", subdomain="ams", data={})

    # generate_3dep
    def generate_3dep(self):
        return self.session.gateway_request("generate_3dep", subdomain="ams", data={})

    # Authenticate
    def authenticate(self):
        return self.session.authenticate(force_login=True)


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
    status.set_defaults(func=Tool.status)

    # jobs
    jobs = subparsers.add_parser("jobs", parents=[common], help="list the active jobs")
    jobs.set_defaults(func=Tool.jobs)

    # manifest
    manifest = subparsers.add_parser("manifest", parents=[common], help="build and update the manifest")
    manifest.set_defaults(func=Tool.manifest)

    # atl03
    atl03 = subparsers.add_parser("atl03", parents=[common], help="update atl03 product")
    atl03.add_argument('--csv_file',        type=str,               required=True) # conus_perbeam_corrections_draft2.csv
    atl03.set_defaults(func=Tool.generate_atl03)

    # atl13
    atl13 = subparsers.add_parser("atl13", parents=[common], help="update atl13 product")
    atl13.add_argument('--shapefile',       type=str,               default="ATL13_Inland_Water_Body_Mask_v3_20191220.shp")
    atl13.add_argument('--mappings',        type=str,               default="atl13_mappings.json")
    atl13.add_argument('--granules',        type=str,               default="atl13_granules.csv")
    atl13.set_defaults(func=Tool.generate_atl13)

    # atl24
    atl24 = subparsers.add_parser("atl24", parents=[common], help="update atl24 product")
    atl24.add_argument('--csv_file',        type=str,               default="atl24_v3_granule_collection.csv")
    atl24.set_defaults(func=Tool.generate_atl24)

    # casals1b
    casals1b = subparsers.add_parser("casals1b", parents=[common], help="update casals1b product")
    casals1b.add_argument('--csv_file',     type=str,               default="casals1b_collection.csv")
    casals1b.set_defaults(func=Tool.generate_casals1b)

    # is2gt
    is2gt = subparsers.add_parser("is2gt", parents=[common], help="update is2gt product")
    is2gt.add_argument('--csv_file',        type=str,               default=None)
    is2gt.set_defaults(func=Tool.generate_is2gt)

    # 3dep
    usgs3dep = subparsers.add_parser("usgs3dep", parents=[common], help="update 3dep product")
    usgs3dep.set_defaults(func=Tool.generate_3dep)

    # authenticate
    authenticate = subparsers.add_parser("authenticate", parents=[common], help="force re-authentication of user account")
    authenticate.set_defaults(func=Tool.authenticate)

    # parse command line
    args = parser.parse_args()

    # create tool
    tool = Tool(args)

    # route command
    try:
        result = args.func(tool)
        if result:
            print(f'{json.dumps(result, indent=2)}')
    except Exception as e:
        if args.verbose: raise
        print(f"Unhandled error: {e}", file=sys.stderr)

# running via direct invocation
if __name__ == "__main__": main()
