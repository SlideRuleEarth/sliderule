#
# Generates the ATL13 inputs to the AMS generate_atl13 gateway api and uploads them to s3
#
#   $ make all          # granules + mappings + upload
#   $ make upload-shapefile   # one time, or when the water body mask changes
#
#   then: POST /generate_atl13 {"shapefile": "$(SHAPEFILE_NAME).shp", "mappings": "atl13_mappings.json", "granules": "atl13_granules.csv"}
#
#   The granule cache (list of ATL13 granules with their full s3 paths) is written by the granules
#   script on its first run and read by the mappings script, so granules must run first; delete
#   the cache to pick up newly released granules.
#

PROJECT_BUCKET ?= sliderule
PROJECT_FOLDER ?= cf
DESTINATION = s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/

DATA_DIR ?= /data/ATL13
GRANULE_CACHE = $(DATA_DIR)/atl13_granules.txt
GRANULES_CSV = $(DATA_DIR)/atl13_granules.csv
MAPPINGS_JSON = $(DATA_DIR)/atl13_mappings.json
SHAPEFILE_NAME = ATL13_Inland_Water_Body_Mask_v3_20191220

DOMAIN ?= slideruleearth.io
ORGANIZATION ?= developers
CONCURRENCY ?= 8

all: granules mappings upload ## generate the granules and mappings files and upload them

granules: ## generate the granules csv (footprint and begin time of each granule); creates the granule cache if missing
	python scripts/atl13_gen_granules.py --granule_cache $(GRANULE_CACHE) --atl13_granules $(GRANULES_CSV)

mappings: ## generate the mappings json (granules crossing each water body) from the granule cache
	python scripts/atl13_gen_mappings.py --input_file $(GRANULE_CACHE) --mapping_file $(MAPPINGS_JSON) --domain $(DOMAIN) --organization $(ORGANIZATION) --concurrency $(CONCURRENCY)

upload: ## upload the granules and mappings files to the ams folder
	aws s3 cp $(GRANULES_CSV) $(DESTINATION)
	aws s3 cp $(MAPPINGS_JSON) $(DESTINATION)

upload-shapefile: ## upload the water body mask shapefile and its sidecar files to the ams folder
	aws s3 cp $(DATA_DIR)/ $(DESTINATION) --recursive --exclude "*" --include "$(SHAPEFILE_NAME).*"

help: ## That's me!
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

.PHONY: all granules mappings upload upload-shapefile help
