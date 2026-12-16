# {
#     "last_job_id": <job_id>,
#     "jobs": {
#         "<job_id>": <status>
#     }
# }

import json
import os

# ###############################
# Database
# ###############################

class Database:

    def __init__(self, filename):
        self.filename = filename
        try:
            # read database
            with open(filename, "r") as file:
                self.database = json.load(file)
        except FileNotFoundError:
            # create database
            os.makedirs(os.path.dirname(filename), exist_ok=True)
            with open(filename, "w") as file:
                self.database = {"last_job_id": None, "jobs": {}}
                json.dump(self.database, file)

    @property
    def jobs(self):
        return self.database["jobs"]

    @property
    def last_job_id(self):
        return self.database["last_job_id"]

    # Add job
    def add_job(self, job_id, job):
        self.database["jobs"][job_id] = job

    # Set last job id
    def set_last_job(self, job_id):
        self.database["last_job_id"] = job_id

    # Write database out to file
    def write(self, filename=None):
        filename = filename or self.filename
        # written via a temporary file so that an interrupt cannot truncate the database
        tmp_filename = f"{filename}.tmp"
        with open(tmp_filename, "w") as file:
            json.dump(self.database, file, indent=2)
        os.replace(tmp_filename, filename)

    # Remove database (not recoverable)
    def remove(self):
        if os.path.exists(self.filename):
            os.remove(self.filename)
