
list-granules:
	python scripts/build.py --list_granules

partition-test:
	python scripts/build.py --partition --test

partition:
	python scripts/build.py --credentials
	sliderule-runner submit p1 scripts/partition_runner.py /data/ATL06/atl06_granules.txt --vcpus 1 --memory 8000 --image pysr:unstable --secrets ~/.sliderule_secrets

list-partitions:
	python scripts/build.py --list_tiles

tile-test:
	python scripts/build.py --tile --workers 4 --test

tile:
	python scripts/build.py --credentials
	sliderule-runner submit t1 scripts/tile_runner.py /data/ATL06/atl06_tiles.txt --image pysr:unstable --secrets ~/.sliderule_secrets

stat-test:
	python scripts/build.py --stat --test

stat:
	python scripts/build.py --credentials
	sliderule-runner submit s2 scripts/stat_runner.py /data/ATL06/atl06_stats_l7.txt --image pysr:unstable --vcpus 2 --memory 8000 --secrets ~/.sliderule_secrets

stack:
	python scripts/build.py --stack --stat_level 6
	python scripts/build.py --stack --stat_level 5
	python scripts/build.py --stack --stat_level 4
	python scripts/build.py --stack --stat_level 3
	python scripts/build.py --stack --stat_level 2
	python scripts/build.py --stack --stat_level 1
	python scripts/build.py --stack --stat_level 0

manifest:
	python scripts/build.py --manifest

ducklake:
	python scripts/build_ducklake.py --upload