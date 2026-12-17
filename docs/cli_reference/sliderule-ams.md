---
title: sliderule-ams
description: User guide and reference for the sliderule-ams command line tool
---

`sliderule-ams` is a command line tool for managing the SlideRule Asset Metadata Service (AMS). The AMS answers metadata queries for a set of datasets (ATL03, ATL13, ATL24, CASALS-1B, IS2GT, and USGS 3DEP) from DuckDB databases stored in S3. The tool is used to generate new versions of those databases, rebuild the manifest that tells the AMS which database to use for each dataset, and monitor the jobs that do the work.

```{admonition} Asynchronous Jobs
:class: attention

The commands that generate databases and rebuild the manifest do not wait for the work to finish. Each one starts a job in the AMS and returns a job ID straight away. Use [`status`](#ams-cmd-status) and [`logs`](#ams-cmd-logs) to follow the job until it finishes.
```

# Quick Start

```{code-block} bash

# Generate a new ATL24 database from a collection file in the AMS folder
sliderule-ams atl24 --csv_file atl24_v3_granule_collection.csv

# Check on the job that was just started
sliderule-ams status

# Once the job is complete, point the manifest at the new database
sliderule-ams manifest
sliderule-ams status

# Confirm which database each dataset is now using
sliderule-ams info

```

The tool remembers the ID of the last job it started, so `status` and `logs` follow that job unless you pass `--job_id`. See [The Job Database](#ams-job-database).

# Usage

```{code-block} text
sliderule-ams <command> [options]
```

```{list-table}
:header-rows: 1

* - Command
  - Purpose
* - [`status`](#ams-cmd-status)
  - Show the status of a job
* - [`logs`](#ams-cmd-logs)
  - Show the logs of a job
* - [`jobs`](#ams-cmd-jobs)
  - List the active jobs
* - [`info`](#ams-cmd-info)
  - Show the environment version and the manifest
* - [`manifest`](#ams-cmd-manifest)
  - Build and update the manifest
* - [`atl03`](#ams-cmd-atl03)
  - Generate the ATL03 database
* - [`atl13`](#ams-cmd-atl13)
  - Generate the ATL13 database
* - [`atl24`](#ams-cmd-atl24)
  - Generate the ATL24 database
* - [`casals1b`](#ams-cmd-casals1b)
  - Generate the CASALS-1B database
* - [`is2gt`](#ams-cmd-is2gt)
  - Generate the IS2GT database
* - [`usgs3dep`](#ams-cmd-usgs3dep)
  - Generate the USGS 3DEP database
* - [`authenticate`](#ams-cmd-authenticate)
  - Force re-authentication of your user account
```

Run `sliderule-ams --help` for a list of commands, or `sliderule-ams <command> --help` for the options of a specific command.

(ams-common-options)=
# Common Options

The following options are accepted by **every** command. They are attached to each subcommand, so they must appear **after** the command name:

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--domain <domain>`
  - `slideruleearth.io`
  - Domain of the SlideRule service to connect to. Requests are sent to `https://ams.<domain>`.
* - `--database <file>`
  - `~/.cache/sliderule/ams_database.json`
  - Location of the local database that remembers your jobs (see [The Job Database](#ams-job-database)).
```

```{note}
Every command creates a SlideRule session and authenticates you before it runs. The AMS gateway only accepts requests that carry a valid SlideRule access token.
```

---

# Command Reference

## Job Commands

(ams-cmd-status)=
### `status`
```{code-block} text
sliderule-ams status [--job_id <id>] [common options]
```

Prints the record of a job and saves it to the local database.

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--job_id <id>`
  - Last job started
  - ID of the job to show. If omitted, the ID of the last job started by this tool is used.
```

The job record has the following fields:

```{list-table}
:header-rows: 1

* - Field
  - Description
* - `id`
  - The job ID.
* - `action`
  - The gateway API the job runs (for example `generate_atl24` or `build_manifest`). See [Gateway APIs](#ams-gateway-apis).
* - `status`
  - `pending` until the job starts, then `running`, and finally `complete` or `error`.
* - `updated`
  - When the record was last updated (ISO 8601, UTC).
* - `lambda`, `request_id`, `log_stream`
  - The Lambda function, invocation, and CloudWatch log stream running the job. Present once the job is running.
* - `result`
  - The value returned by the job. Present when `status` is `complete` (see [Job Results](#ams-job-results)).
* - `error`
  - Description of what went wrong. Present when `status` is `error`.
```

```{important}
A job that times out or is otherwise terminated stays `running`. Jobs can run for up to 15 minutes; a job that has been `running` for longer than that has stopped, and its logs show why.
```

#### Examples
```{code-block} bash
# status the last job started
sliderule-ams status

# status a specific job
sliderule-ams status --job_id 3f0c1a52-7d4e-4b8a-9f61-2c5e8d0b7a14
```

(ams-cmd-logs)=
### `logs`
```{code-block} text
sliderule-ams logs [--job_id <id>] [--tail] [common options]
```

Prints the log messages written by a job, exactly as they appear in CloudWatch. The logs can be requested while the job is still running; a job that has not started yet has no logs.

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--job_id <id>`
  - Last job started
  - ID of the job to show. If omitted, the ID of the last job started by this tool is used.
* - `--tail`
  - False
  - If the logs are too large to return in full, show the end of the logs instead of the start.
```

The logs of a job are returned in a single response that is limited to a little under 6 MB. If the logs are larger than that, they are truncated and the following message is printed to standard error:

```{code-block} text
Logs truncated to fit in the response; showing the first part
```

Use `--tail` to see the last part instead, which is usually where an error is reported.

#### Examples
```{code-block} bash
# show the logs of the last job started
sliderule-ams logs

# show the end of the logs of a specific job
sliderule-ams logs --job_id 3f0c1a52-7d4e-4b8a-9f61-2c5e8d0b7a14 --tail
```

(ams-cmd-jobs)=
### `jobs`
```{code-block} text
sliderule-ams jobs [common options]
```

Lists the records of every job that is `pending` or `running`, oldest first. This includes jobs started by other users, so it can be used to check whether someone else is already regenerating a database. Each record has the same fields as the output of [`status`](#ams-cmd-status).

Because a terminated job stays `running`, a job that has stopped can continue to appear in this list until its record expires (see [Job Retention](#ams-job-retention)).

#### Examples
```{code-block} bash
sliderule-ams jobs
```

## Manifest Commands

(ams-cmd-info)=
### `info`
```{code-block} text
sliderule-ams info [common options]
```

Prints the version of the environment the AMS was deployed from and the current manifest. The manifest maps each dataset to the S3 location of the database its queries are answered from. A dataset that has no entry in the manifest is shown as `null`.

```{code-block} json
{
  "environment_version": "<version>",
  "manifest": {
    "atl03r7": "s3://<bucket>/<folder>/ams/atl03r7-2026-11-02-14-20-11.db",
    "atl13r7": "s3://<bucket>/<folder>/ams/atl13r7-2026-10-21-09-41-37.db",
    "atl24r3": "s3://<bucket>/<folder>/ams/atl24r3-2026-10-29-13-05-00.db",
    "casals1b": "s3://<bucket>/<folder>/ams/casals1b-2026-09-30-16-12-45.db",
    "is2gt": "s3://<bucket>/<folder>/ams/is2gt-2026-07-28-12-48-00.db",
    "3dep": null
  }
}
```

#### Examples
```{code-block} bash
sliderule-ams info
```

(ams-cmd-manifest)=
### `manifest`
```{code-block} text
sliderule-ams manifest [common options]
```

Starts a job that rebuilds the manifest. The job lists the databases in the AMS folder of the project bucket and, for each dataset, points the manifest at the database with the latest timestamp in its name (see [Database Naming](#ams-database-naming)). A dataset with no database in the folder keeps its current manifest entry.

When the job is complete, its result is the new manifest entry for each dataset that was found.

```{important}
Generating a database does **not** change the database that the AMS uses. Run `manifest` after a generate job is complete for the new database to take effect.
```

#### Examples
```{code-block} bash
sliderule-ams manifest
sliderule-ams status
```

## Generate Commands

Each of the following commands starts a job that builds a new DuckDB database for one dataset and uploads it to the AMS folder of the project bucket, `s3://<bucket>/<folder>/ams/`. The job reads its inputs from that same folder.

```{note}
Input files are given **by filename only**. Any directory in the value is discarded, so `--csv_file /home/me/data/collection.csv` reads `s3://<bucket>/<folder>/ams/collection.csv`. Upload the input files to the AMS folder before starting the job.
```

(ams-cmd-atl03)=
### `atl03`
```{code-block} text
sliderule-ams atl03 --csv_file <filename> [common options]
```

Generates the ATL03 database (`atl03r7`) of per-granule, per-beam geolocation corrections.

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--csv_file <filename>`
  - *(required)*
  - CSV file with the columns `granule`, `beam`, `shift_N_m`, `shift_E_m`, and `shift_U_m` (for example `conus_perbeam_corrections_draft2.csv`).
```

#### Examples
```{code-block} bash
sliderule-ams atl03 --csv_file conus_perbeam_corrections_draft2.csv
```

(ams-cmd-atl13)=
### `atl13`
```{code-block} text
sliderule-ams atl13 [options] [common options]
```

Generates the ATL13 database (`atl13r7`) from the inland water body mask, the reference ID to granule mappings, and the granule footprints.

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--shapefile <filename>`
  - `ATL13_Inland_Water_Body_Mask_v3_20191220.shp`
  - Shapefile of the inland water body mask. The sidecar files that share its name (`.dbf`, `.shx`, `.prj`, ...) are downloaded with it and must also be in the AMS folder.
* - `--mappings <filename>`
  - `atl13_mappings.json`
  - JSON file of the reference ID to granule mappings, generated by `targets/atl13/scripts/atl13_gen_mappings.py`.
* - `--granules <filename>`
  - `atl13_granules.csv`
  - CSV file of the footprint and begin time of each granule, generated by `targets/atl13/scripts/atl13_gen_granules.py`.
```

#### Examples
```{code-block} bash
# generate from the default input files
sliderule-ams atl13

# generate from a new set of mappings and granules
sliderule-ams atl13 --mappings atl13_mappings_v2.json --granules atl13_granules_v2.csv
```

(ams-cmd-atl24)=
### `atl24`
```{code-block} text
sliderule-ams atl24 [--csv_file <filename>] [common options]
```

Generates the ATL24 database (`atl24r3`) of per-granule, per-beam bathymetry statistics and footprints.

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--csv_file <filename>`
  - `atl24_v3_granule_collection.csv`
  - CSV file of the ATL24 granule collection, generated by `targets/atl24/scripts/stat_atl24r3.py` and `targets/atl24/scripts/summarize_stats.py`. May be gzipped.
```

#### Examples
```{code-block} bash
sliderule-ams atl24
```

(ams-cmd-casals1b)=
### `casals1b`
```{code-block} text
sliderule-ams casals1b [--csv_file <filename>] [common options]
```

Generates the CASALS-1B database (`casals1b`).

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--csv_file <filename>`
  - `casals1b_collection.csv`
  - CSV file of the CASALS-1B collection.
```

#### Examples
```{code-block} bash
sliderule-ams casals1b
```

(ams-cmd-is2gt)=
### `is2gt`
```{code-block} text
sliderule-ams is2gt [--cycles <cycle> ...] [common options]
```

Generates the IS2GT database (`is2gt`) of ICESat-2 ground tracks, one point per second, from the reference ground track KML files of up to three cycles. Each cycle is read from its zip file, `IS2_RGTs_cycle<N>_date_time.zip`, in `s3://<bucket>/<folder>/ams/is2gt/`.

Without `--cycles`, the job uses the latest cycle in that folder together with the next cycle, which it fetches from the [ICESat-2 website](https://icesat-2.gsfc.nasa.gov) and uploads to the folder; if the next cycle is not yet published, it uses the cycle before the latest instead.

A KML file that cannot be read is left out, leaving a gap of its reference ground track in its cycle, and the rest of the cycle is used. A cycle that cannot be downloaded or unzipped, or has no KML file that can be read, is left out whole. The job result lists everything that was left out, and why, under `skipped` (the database records how many entries that list has in its metadata). The job fails only when every cycle is left out.

```{list-table}
:header-rows: 1

* - Option
  - Default
  - Description
* - `--cycles <cycle> ...`
  - *(none)*
  - Up to three cycle numbers (for example `--cycles 31 32`).
```

#### Examples
```{code-block} bash
sliderule-ams is2gt
sliderule-ams is2gt --cycles 31 32
```

(ams-cmd-usgs3dep)=
### `usgs3dep`
```{code-block} text
sliderule-ams usgs3dep [common options]
```

Generates the USGS 3DEP database (`3dep`). This command takes no input file. The job downloads the catalog from the latest release of the [uw-cryo/stac-3dep-1m](https://github.com/uw-cryo/stac-3dep-1m) repository on GitHub.

#### Examples
```{code-block} bash
sliderule-ams usgs3dep
```

## Account Commands

(ams-cmd-authenticate)=
### `authenticate`
```{code-block} text
sliderule-ams authenticate [common options]
```

Forces a new login to your SlideRule account, replacing any cached access token. Use this when requests are rejected as unauthorized, or to switch to a different account.

#### Examples
```{code-block} bash
sliderule-ams authenticate
```

---

# Additional Topics

### Typical Workflow

```{code-block} bash
# 1. upload the input file to the AMS folder of the project bucket
aws s3 cp atl24_v3_granule_collection.csv s3://<bucket>/<folder>/ams/

# 2. generate the database
sliderule-ams atl24 --csv_file atl24_v3_granule_collection.csv

# 3. monitor until the job is complete (repeat as needed)
sliderule-ams status

# 4. if the job ends in error, find out why
sliderule-ams logs --tail

# 5. point the manifest at the new database and wait for it to complete
sliderule-ams manifest
sliderule-ams status

# 6. confirm the change
sliderule-ams info
```

(ams-gateway-apis)=
### Gateway APIs

Each command sends a single request to `https://ams.<domain>/<api>`:

```{list-table}
:header-rows: 1

* - Command
  - Gateway API
  - Returns
* - `status`
  - `status`
  - Immediately
* - `logs`
  - `logs`
  - Immediately
* - `jobs`
  - `jobs`
  - Immediately
* - `info`
  - `info`
  - Immediately
* - `manifest`
  - `build_manifest`
  - Job ID
* - `atl03`
  - `generate_atl03`
  - Job ID
* - `atl13`
  - `generate_atl13`
  - Job ID
* - `atl24`
  - `generate_atl24`
  - Job ID
* - `casals1b`
  - `generate_casals1b`
  - Job ID
* - `is2gt`
  - `generate_is2gt`
  - Job ID
* - `usgs3dep`
  - `generate_3dep`
  - Job ID
```

The APIs that return a job ID respond with:

```{code-block} json
{
  "job_id": "3f0c1a52-7d4e-4b8a-9f61-2c5e8d0b7a14",
  "status": "pending"
}
```

(ams-job-results)=
### Job Results

When a job is complete, the `result` field of its record holds what the job produced:

```{list-table}
:header-rows: 1

* - Job
  - Result
* - `atl03`, `atl24`, `casals1b`, `is2gt`
  - `source`: the S3 location of the input CSV file (for `is2gt`, the comma separated S3 locations of the cycle zip files); `db`: the S3 location of the new database; for `is2gt` only, `skipped`: each KML file or cycle that was left out, and why.
* - `atl13`
  - `source`: the S3 locations of the `shapefile`, `mappings`, and `granules` inputs; `db`: the S3 location of the new database.
* - `usgs3dep`
  - `release`: the tag of the GitHub release the catalog came from; `db`: the S3 location of the new database.
* - `manifest`
  - The new manifest entry for each dataset that a database was found for.
```

Every generated database also has a `metadata` table that records its source, when it was generated, and the environment version that generated it. The AMS returns this metadata alongside the results of each query.

(ams-database-naming)=
### Database Naming

Generated databases are named `<dataset>-YYYY-MM-DD-HH-MM-SS.db`, using the UTC time the job started, for example `atl24r3-2026-10-29-13-05-00.db`. The datasets are:

```{list-table}
:header-rows: 1

* - Dataset
  - Generated by
* - `atl03r7`
  - `atl03`
* - `atl13r7`
  - `atl13`
* - `atl24r3`
  - `atl24`
* - `casals1b`
  - `casals1b`
* - `is2gt`
  - `is2gt`
* - `3dep`
  - `usgs3dep`
```

Because the timestamp sorts chronologically, [`manifest`](#ams-cmd-manifest) selects the most recently generated database for each dataset. Older databases are left in the folder. To roll back, remove the newer database from the folder and run `manifest` again.

(ams-job-retention)=
### Job Retention

The AMS keeps the record of a job for 7 days after it was last updated, after which `status` and `logs` report the job as unknown. The copy saved in the local database is kept until you delete it.

(ams-job-database)=
### The Job Database

The tool keeps a small JSON database at `~/.cache/sliderule/ams_database.json` (change it with `--database`):

```{code-block} json
{
  "last_job_id": "<job_id>",
  "jobs": {
    "<job_id>": { "...": "the job record from the last status of that job" }
  }
}
```

- `last_job_id` is set whenever a command starts a job. `status` and `logs` use it when `--job_id` is not given.
- `jobs` holds the most recent record returned by `status` for each job.
- Only the commands that start jobs, and `status`, write the database. The other commands only read it.
- The database is written even when a command fails. Delete the file to start over.

### Output Format

The response from the AMS is printed to standard output as indented JSON. `logs` is the exception: it prints the log messages as plain text.

(ams-error-handling)=
### Error Handling

If the AMS rejects a request (for example, an unknown job ID or an expired login), the error is printed as JSON in place of the response:

```{code-block} json
{
  "error": "<HTTP error>",
  "error_description": "<response from the AMS>"
}
```

A rejected request still exits with a status of 0, so scripts should check the output for an `error` field. If the AMS rejects your login, the cached access token is cleared, and the next command logs you in again.

Errors raised by the tool itself, such as running `status` before any job has been started, are printed to standard error and exit with a status of 1:

```{code-block} text
Unhandled error: Missing job id
```
