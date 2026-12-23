# SlideruleEarth Makefile
#
#	|-------------------------------|   |-------------------------------|
#   |   Certbot: ssl certificates   |   |      Recorder: telemetry      |
#   |-------------------------------|   |-------------------------------|
#                  	|
#	|-------------------------------|
#   |    Authenticator: login       |
#   |-------------------------------|
#					|
#	|-------------------------------|   |-------------------------------|
#   |    Provisioner: resources     |   |     Runner: job processing    |
#   |-------------------------------|   |-------------------------------|
#					|
#	|-------------------------------|   |-------------------------------|
#   |  Cluster: science processing  | - |     Asset Metadata System     |
#   |-------------------------------|   |-------------------------------|
#			|				 |
#	|---------------| |-------------|   |-------------------------------|
#   | Python Client | | Web Client  |   |     Command Line Clients      |
#   |---------------| |-------------|   |-------------------------------|
#
# Typical workflows
#
#	- Develop the server code using a debug version
#		$ make config-debug
#		$ make
#		$ make selftest
#
#	- Run and test a release version of the server code
#	  using the python client tests against a local server using the AMS code in the working tree;
#	  starts and stops both itself (the node must already be built)
#		$ make config-release
#		$ make
#		$ make local-test
#
#	- Run and test ams
#		$ make ams-test|delete|create

#	- Run and test authenticator
#		$ make authenticator-test|delete|create
#
#	- Run and test provisioner
#		$ make provisioner-test|delete|create
#
#	- Full deployment (from scratch; must be performed in this order)
#		$ make certbot-create
#		$ make authenticator-create
#		$ make provisioner-create
#		$ make ams-create
#		$ make cluster-docker
#		$ make cluster-docker-push
#		$ make cluster-deploy
#
# The following prerequisites must be installed and configured in your environment:
#
#	- SlideRule Command Line Interface (sliderule-cli)
# 		Go to the clients/python directory and execute `pip install .`
#		Go to the clients/cli directory and execute `pip install .`
#   - GitHub command line client (gh)
#       See https://github.com/cli/cli/blob/trunk/docs/install_linux.md for installation instructions.
#       The user must authenticate to GitHub via `gh auth login`
#   - AWS command line client (awscli)
#       See https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html for installation instructions
#       The user must have up-to-date aws credentials
#   - Docker
#       The user must be logged into the AWS Elastic Container Registry
#   - Pixi
#		The Python client tests run in the `dev` pixi environment defined in clients/python/pyproject.toml
#		The AMS runs and is tested in the pixi environments defined in apps/ams/pixi.toml; the lambda container
#		image is built from the checked in apps/ams/pixi.lock, which `make ams-lock` updates
#		The authenticator, email, provisioner, and runner tests run in the pixi environment in each app's directory
#		The documentation is built in the pixi environment defined in docs/pixi.toml
#		The PySR docker image is built from the checked in apps/pysr/pixi.lock, which `make pysr-lock` updates
#	- AWS credentials with permission to access S3 and AWS Elastic Container Registry (ECR), and log in to ECR
# 		$ aws ecr get-login-password --region us-west-2 | docker login --username AWS --password-stdin 742127912612.dkr.ecr.us-west-2.amazonaws.com
#   - GitHub credentials
#       $ gh auth login
#   - NPM credentials (for publishing the nodejs client; it is not a part of standard release process but is run manually)
#.      $ npm login
#
ROOT = $(shell realpath $(shell pwd)/../..)
BUILD = $(ROOT)/build
STAGE = $(ROOT)/stage

SLIDERULE_BUILD_DIR = $(BUILD)/sliderule
SLIDERULE_STAGE_DIR = $(STAGE)/sliderule
BUILDENV_STAGE_DIR = $(STAGE)/buildenv
ILB_STAGE_DIR = $(STAGE)/ilb
MONITOR_STAGE_DIR = $(STAGE)/monitor
MONITOR_AGENT_STAGE_DIR = $(STAGE)/monitor-agent
AMS_STAGE_DIR = $(STAGE)/ams
CERTBOT_STAGE_DIR = $(STAGE)/certbot
PROVISIONER_STAGE_DIR = $(STAGE)/provisioner
RUNNER_STAGE_DIR = $(STAGE)/runner
AUTHENTICATOR_STAGE_DIR = $(STAGE)/authenticator
RECORDER_STAGE_DIR = $(STAGE)/recorder
EMAIL_STAGE_DIR = $(STAGE)/email
DOCUMENTATION_SOURCE_DIR = $(ROOT)/docs
DOCUMENTATION_STAGE_DIR = $(STAGE)/documentation
DOCUMENTATION_STATIC_DIR = $(DOCUMENTATION_STAGE_DIR)/_static
DOCUMENTATION_HTML_DIR = $(DOCUMENTATION_STAGE_DIR)/_build/html
# kept outside the myst project root, otherwise myst resolves the /openapi links and copies the specs into its own build
DOCUMENTATION_OPENAPI_DIR = $(STAGE)/openapi
DOCUMENTATION_ASSET_DIR = /data/web
DOCUMENTATION_PIXI_RUN = pixi run --locked --manifest-path $(DOCUMENTATION_SOURCE_DIR)/pixi.toml
PYTHON_STAGE_DIR = $(STAGE)/python
PYTHON_CLIENT_DIR = $(ROOT)/clients/python
PYTHON_EXAMPLES_DIR = $(PYTHON_CLIENT_DIR)/examples
PIXI_RUN = pixi run --manifest-path $(PYTHON_CLIENT_DIR)/pyproject.toml --environment dev
PIXI_PUBLISH = pixi run --locked --manifest-path $(PYTHON_CLIENT_DIR)/pyproject.toml --environment publish
NODEJS_STAGE_DIR = $(STAGE)/nodejs
NODEJS_CLIENT_DIR = $(ROOT)/clients/nodejs
CLI_STAGE_DIR = $(STAGE)/cli
CLI_CLIENT_DIR = $(ROOT)/clients/cli
PYSR_STAGE_DIR = $(STAGE)/pysr

INSTALLDIR ?= $(SLIDERULE_STAGE_DIR)
DOCKEROPTS ?= # --progress=plain --no-cache

IPV4 ?= $(shell (ip route get 1 | sed -n 's/^.*src \([0-9.]*\) .*$$/\1/p'))
ENVVER ?= $(shell cd ../../ && git describe --abbrev --dirty --always --tags --long)
ARCH ?= $(shell arch)
TIMESTAMP ?= $(shell date +%Y%m%d%H%M%S)

DOMAIN ?= slideruleearth.io
BASE_DOMAIN ?= $(basename $(DOMAIN))
PUBLIC_CLUSTER ?= sliderule
CLUSTER ?= developers
VERSION ?= unstable
BRANCH ?= main
SUPPORT_EMAIL ?= support@$(DOMAIN)
USERS_EMAIL ?= users@$(DOMAIN)
CORS_ALLOW_ORIGINS ?= "https://client.$(DOMAIN)"

PROJECT_BUCKET = sliderule
PROJECT_FOLDER = cf
PROJECT_PUBLIC_BUCKET = sliderule-public
PROJECT_WEBSITE_BUCKET = $(BASE_DOMAIN)-documentation-dot
AWS_ACCOUNT = 742127912612
AWS_REGION = us-west-2
CONTAINER_REGISTRY = $(AWS_ACCOUNT).dkr.ecr.$(AWS_REGION).amazonaws.com

PUBLIC_IP ?= 127.0.0.1
NODE_CAPACITY ?= 1
TTL ?= 60

AMS_STACKNAME = ams-$(BASE_DOMAIN)
AMS_SERVICES = atl03 atl13 atl24 casals1b is2gt usgs3dep gateway
AUTHENTICATOR_STACKNAME = authenticator-$(BASE_DOMAIN)
PROVISIONER_STACKNAME = provisioner-$(BASE_DOMAIN)
RUNNER_STACKNAME = runner-$(BASE_DOMAIN)
CERTBOT_STACKNAME = certbot-$(BASE_DOMAIN)
EMAIL_STACKNAME = email-$(BASE_DOMAIN)
DOCUMENTATION_STACKNAME = documentation-$(BASE_DOMAIN)
# not scoped to domain (we only want one)
RECORDER_STACKNAME = recorder

AMS_HOSTNAME = ams.$(DOMAIN)
AUTHENTICATOR_HOSTNAME = login.$(DOMAIN)
PROVISIONER_HOSTNAME = provisioner.$(DOMAIN)
RUNNER_HOSTNAME = runner.$(DOMAIN)
DOCUMENTATION_HOSTNAME = docs.$(DOMAIN)

AUTHENTICATOR_ZIPFILE = $(AUTHENTICATOR_STACKNAME).zip
PROVISIONER_ZIPFILE = $(PROVISIONER_STACKNAME).zip
RUNNER_ZIPFILE = $(RUNNER_STACKNAME).zip
CERTBOT_ZIPFILE = $(CERTBOT_STACKNAME).zip
EMAIL_ZIPFILE = $(EMAIL_STACKNAME).zip
EMAIL_CONTACTS_BACKUP ?= /data/contacts-backup.json

ALERT_STREAM = recorder-firehose-alerts
TELEMETRY_STREAM = recorder-firehose-telemetry

JWT_ISSUER = https://$(AUTHENTICATOR_HOSTNAME)
USERS_FILENAME = users.json
TRUSTED_REDIRECT_HOSTS ?= "$(DOMAIN) localhost 127.0.0.1"

HOSTED_ZONE_ID = $(shell aws route53 list-hosted-zones-by-name \
  --dns-name $(DOMAIN) \
  --query "HostedZones[?Name=='$(DOMAIN).'].Id" \
  --output text | sed 's|/hostedzone/||')
CERTIFICATE_ARN = $(shell aws cloudformation describe-stacks \
  --stack-name $(CERTBOT_STACKNAME) \
  --region us-west-2 \
  --query 'Stacks[0].Outputs[?OutputKey==`CertificateArn`].OutputValue' \
  --output text)
DESTROY_LAMBDA_ARN = $(shell aws cloudformation describe-stacks \
  --stack-name $(PROVISIONER_STACKNAME) \
  --region us-west-2 \
  --query 'Stacks[0].Outputs[?OutputKey==`DestroyLambdaArn`].OutputValue' \
  --output text)
SCHEDULE_LAMBDA_ARN = $(shell aws cloudformation describe-stacks \
  --stack-name $(PROVISIONER_STACKNAME) \
  --region us-west-2 \
  --query 'Stacks[0].Outputs[?OutputKey==`ScheduleLambdaArn`].OutputValue' \
  --output text)
JWT_SIGNING_KEY_ARN = $(shell aws cloudformation describe-stacks \
  --stack-name $(AUTHENTICATOR_STACKNAME) \
  --region us-west-2 \
  --query 'Stacks[0].Outputs[?OutputKey==`JWTSigningKeyArn`].OutputValue' \
  --output text)
DISTRIBUTION_ID = $(shell aws cloudfront list-distributions \
  --query "DistributionList.Items[?Aliases.Items[0]=='$(DOCUMENTATION_HOSTNAME)'].Id" \
  --output text)

USERCFG ?= # e.g. -DSKIP_STATIC_ANALYSIS=1
RUNNER ?= # e.g. valgrind
BUILD_CONFIG ?= release
BUILD_CMD ?= sh -c "cd $(ROOT)/targets/slideruleearth && make config-$(BUILD_CONFIG) && make"
RUN_CMD ?= $(ROOT)/apps/sliderule/scripts/server.lua
ARGS ?=

CLANG_VER ?= ""
CLANG_CFG = export CC=clang$(CLANG_VER) && export CXX=clang++$(CLANG_VER)

COMMON_CFG := -DINSTALLDIR=$(INSTALLDIR)
COMMON_CFG += -DUSE_HDF_PACKAGE=ON
COMMON_CFG += $(USERCFG)

DEBUG_CFG := -DCMAKE_BUILD_TYPE=Debug
DEBUG_CFG += -DCMAKE_USER_MAKE_RULES_OVERRIDE=$(ROOT)/apps/sliderule/platforms/linux/ClangOverrides.txt -D_CMAKE_TOOLCHAIN_PREFIX=llvm-
DEBUG_CFG += -DENABLE_ADDRESS_SANITIZER=ON
DEBUG_CFG += -DSKIP_STATIC_ANALYSIS=OFF      # ON to disable static analysis for faster debug builds, set to OFF before committing
DEBUG_CFG += $(COMMON_CFG)

RELEASE_CFG := -DCMAKE_BUILD_TYPE=Release
RELEASE_CFG += $(COMMON_CFG)

RELEASE ?= # vX.Y.Z

########################
# Local Build Targets
########################

all: ## build the node using the local configuration
	make -j8 -C $(SLIDERULE_BUILD_DIR)
	make -C $(SLIDERULE_BUILD_DIR) install

prep: ## create temporary directories needed for build
	mkdir -p $(SLIDERULE_BUILD_DIR)

config: prep ## configure the node for typical development
	cd $(SLIDERULE_BUILD_DIR) && $(CLANG_CFG) && cmake $(DEBUG_CFG) -DMAX_FREE_STACK_SIZE=1 -DSKIP_STATIC_ANALYSIS=ON $(ROOT)/apps/sliderule

config-debug: prep ## configure the node for running locally with debug symbols, tracing, optimizations off, static analysis, and address sanitizer
	cd $(SLIDERULE_BUILD_DIR) && $(CLANG_CFG) && cmake $(DEBUG_CFG) -DMAX_FREE_STACK_SIZE=1 -DENABLE_TRACING=ON $(ROOT)/apps/sliderule

config-release: prep ## configure node to run a release version locally
	cd $(SLIDERULE_BUILD_DIR) && cmake $(RELEASE_CFG) -DMAX_FREE_STACK_SIZE=1 $(ROOT)/apps/sliderule

run: ## run the node locally
	LOG_FORMAT=FMT_TEXT \
	IPV4=$(IPV4) \
	ENVIRONMENT_VERSION=$(ENVVER) \
	PROJECT_BUCKET=$(PROJECT_BUCKET) \
	PROJECT_FOLDER=$(PROJECT_FOLDER) \
	PROJECT_REGION=$(AWS_REGION) \
	ORCHESTRATOR=http://127.0.0.1:8050 \
	CLUSTER=localhost \
	SERVICE=localhost \
	DOMAIN=localhost \
	CONTAINER_REGISTRY=$(CONTAINER_REGISTRY) \
	$(RUNNER) $(INSTALLDIR)/bin/sliderule $(RUN_CMD)

build: ## build the code using the build environment docker container
	docker run \
		$(DOCKEROPTS) \
		--network host \
		--user $(shell id -u):$(shell id -g) \
		-v $(shell realpath ~/.ssh):/root/.ssh \
		-v $(ROOT):$(ROOT) \
		-v /data:/data \
		-e IPV4=$(IPV4) \
		-e ROOT=$(ROOT) \
		-e GITNAME="$(shell git config user.name)" \
		-e GITEMAIL="$(shell git config user.email)" \
		-e LOG_FORMAT=FMT_TEXT \
		-e ENVIRONMENT_VERSION=$(ENVVER) \
		-e PROJECT_BUCKET=$(PROJECT_BUCKET) \
		-e PROJECT_FOLDER=$(PROJECT_FOLDER) \
		-e PROJECT_REGION=$(AWS_REGION) \
		-e ORCHESTRATOR=http://127.0.0.1:8050 \
		-e CLUSTER=localhost \
		-e SERVICE=localhost \
		-e DOMAIN=localhost \
		-e CONTAINER_REGISTRY=$(CONTAINER_REGISTRY) \
		--rm \
		--name buildenv \
		$(CONTAINER_REGISTRY)/sliderule-buildenv:latest \
		$(BUILD_CMD)

job: ## execute the job runner locally
	LOG_FORMAT=FMT_TEXT \
	IPV4=$(IPV4) \
	ENVIRONMENT_VERSION=$(ENVVER) \
	PROJECT_BUCKET=$(PROJECT_BUCKET) \
	PROJECT_FOLDER=$(PROJECT_FOLDER) \
	PROJECT_REGION=$(AWS_REGION) \
	CLUSTER=localhost \
	SERVICE=localhost \
	DOMAIN=localhost \
	CONTAINER_REGISTRY=$(CONTAINER_REGISTRY) \
	$(INSTALLDIR)/bin/sliderule $(ROOT)/apps/sliderule/scripts/job_runner.lua $(ARGS)

selftest: ## run the self test on the node code
	make run RUN_CMD=$(ROOT)/apps/sliderule/scripts/test_runner.lua

openapi: ## bundle and lint the openapi docs for sliderule
	make sliderule-openapi
	make ams-openapi
	make ilb-openapi
	make authenticator-openapi
	make runner-openapi
	make provisioner-openapi

sliderule-openapi: ## build, bundle, and lint the open api docs for sliderule
	make run RUN_CMD="$(ROOT)/apps/sliderule/scripts/openapi.lua $(INSTALLDIR)/etc/sliderule/openapi/sliderule"
	npx --yes @redocly/cli bundle $(INSTALLDIR)/etc/sliderule/openapi/sliderule/openapi.json -o $(INSTALLDIR)/etc/sliderule/openapi/sliderule.json
	- npx --yes @redocly/cli lint $(INSTALLDIR)/etc/sliderule/openapi/sliderule.json

%-openapi: ## bundle and lint openapi docs
	mkdir -p $(INSTALLDIR)/etc/sliderule/openapi/$*
	cp -R $(ROOT)/apps/$*/openapi/* $(INSTALLDIR)/etc/sliderule/openapi/$*
	sed -i 's/$${VERSION}/$(shell cat $(ROOT)/version.txt)/' $(INSTALLDIR)/etc/sliderule/openapi/$*/openapi.yml
	npx --yes @redocly/cli bundle $(INSTALLDIR)/etc/sliderule/openapi/$*/openapi.yml -o $(INSTALLDIR)/etc/sliderule/openapi/$*.json --ext json
	- npx --yes @redocly/cli lint --config $(INSTALLDIR)/etc/sliderule/openapi/$*/redocly.yml $(INSTALLDIR)/etc/sliderule/openapi/$*.json

python-publish: ## build and publish the python client
	- rm -Rf $(PYTHON_STAGE_DIR)
	cd $(PYTHON_CLIENT_DIR) && $(PIXI_PUBLISH) python -m build --outdir $(PYTHON_STAGE_DIR)
	@if ls $(PYTHON_STAGE_DIR) | grep -q '\.dev'; then \
		echo "ERROR: refusing to publish development version: $$(ls $(PYTHON_STAGE_DIR))"; \
		exit 1; \
	fi
	$(PIXI_PUBLISH) twine check --strict $(PYTHON_STAGE_DIR)/*
	@echo "Publishing the sliderule python client: $$(ls $(PYTHON_STAGE_DIR))"
	$(PIXI_PUBLISH) twine upload --verbose $(PYTHON_STAGE_DIR)/*

python-test: ## run python client tests
	cd $(PYTHON_CLIENT_DIR) && $(PIXI_RUN) coverage run -m pytest --domain $(DOMAIN) --organization $(CLUSTER) $(ARGS)
	cd $(PYTHON_CLIENT_DIR) && $(PIXI_RUN) coverage report -m

local-test: ## run python client tests against a local node and AMS; uses ARGS, RUN_VIA_DOCKER
	AMS_LAMBDA_ENDPOINT=http://localhost:19000 LOG_DIR=$(STAGE)/local-test ARGS="$(ARGS)" RUN_VIA_DOCKER="$(RUN_VIA_DOCKER)" utilities/local_test.sh

cli-publish: ## build and publish the command line tool
	- rm -Rf $(CLI_STAGE_DIR)
	cd $(CLI_CLIENT_DIR) && $(PIXI_PUBLISH) python -m build --outdir $(CLI_STAGE_DIR)
	@if ls $(CLI_STAGE_DIR) | grep -q '\.dev'; then \
		echo "ERROR: refusing to publish development version: $$(ls $(CLI_STAGE_DIR))"; \
		exit 1; \
	fi
	$(PIXI_PUBLISH) twine check --strict $(CLI_STAGE_DIR)/*
	@echo "Publishing the sliderule command line tool: $$(ls $(CLI_STAGE_DIR))"
	$(PIXI_PUBLISH) twine upload --verbose $(CLI_STAGE_DIR)/*

nodejs-publish: ## build and publish the nodejs client (requires: npm login)
	-rm -Rf $(NODEJS_STAGE_DIR)
	mkdir -p $(NODEJS_STAGE_DIR)
	cp -R $(NODEJS_CLIENT_DIR)/sliderule $(NODEJS_STAGE_DIR)
	cp $(NODEJS_CLIENT_DIR)/utils/modpkg.js $(NODEJS_STAGE_DIR)
	cd $(NODEJS_STAGE_DIR) && node modpkg.js
	cd $(NODEJS_STAGE_DIR)/sliderule && npm publish --access public

nodejs-test: ## run nodejs client unit tests against public cluster
	DOMAIN=$(DOMAIN) \
	ORGANIZATION=$(CLUSTER) \
	jest $(NODEJS_CLIENT_DIR)/sliderule/tests \
	--setupFiles $(NODEJS_CLIENT_DIR)/sliderule/tests/test.config.js

########################
# Docker Build Targets
########################

sliderule-buildenv-docker: ## build and push sliderule build environment docker image
	-rm -Rf $(BUILDENV_STAGE_DIR)
	mkdir -p $(BUILDENV_STAGE_DIR)
	cp docker/sliderule/Dockerfile.buildenv $(BUILDENV_STAGE_DIR)/Dockerfile
	cp docker/sliderule/.bashrc $(BUILDENV_STAGE_DIR)
	cd $(BUILDENV_STAGE_DIR); docker build $(DOCKEROPTS) -t $(CONTAINER_REGISTRY)/sliderule-buildenv:latest .
	docker run -it -v ./docker/sliderule:/host --rm --name buildenv $(CONTAINER_REGISTRY)/sliderule-buildenv:latest /bin/bash -c "cat /libdep.lock > /host/libdep-$(ARCH).lock"
	docker push $(CONTAINER_REGISTRY)/sliderule-buildenv:latest

sliderule-docker: ## build sliderule docker image using buildenv container; needs VERSION
	-rm -Rf $(SLIDERULE_STAGE_DIR)
	mkdir -p $(SLIDERULE_STAGE_DIR)/sliderule
	# stage only git-tracked files (as they are in the working tree), plus .git for the commit info baked in by cmake
	cd $(ROOT) && git ls-files -z | rsync -a --from0 --files-from=- --ignore-missing-args ./ $(SLIDERULE_STAGE_DIR)/sliderule
	rsync -a $(ROOT)/.git $(SLIDERULE_STAGE_DIR)/sliderule
	cp docker/sliderule/Dockerfile.runtime $(SLIDERULE_STAGE_DIR)/Dockerfile
	cp docker/sliderule/docker-entrypoint.sh $(SLIDERULE_STAGE_DIR)/
	cd $(SLIDERULE_STAGE_DIR); docker build $(DOCKEROPTS) --build-arg repo=$(CONTAINER_REGISTRY) -t $(CONTAINER_REGISTRY)/sliderule:$(VERSION) .

ilb-docker: ## build intelligent load balancer docker image; needs VERSION
	-rm -Rf $(ILB_STAGE_DIR)
	mkdir -p $(ILB_STAGE_DIR)
	cp docker/ilb/Dockerfile $(ILB_STAGE_DIR)
	cp $(ROOT)/apps/ilb/haproxy.cfg $(ILB_STAGE_DIR)
	cp $(ROOT)/apps/ilb/orchestrator.lua $(ILB_STAGE_DIR)
	cp $(ROOT)/apps/ilb/analyzer.lua $(ILB_STAGE_DIR)
	cp $(ROOT)/apps/sliderule/packages/core/extensions/json.lua $(ILB_STAGE_DIR)
	cp $(ROOT)/apps/sliderule/packages/core/extensions/prettyprint.lua $(ILB_STAGE_DIR)
	cd $(ILB_STAGE_DIR) && docker build $(DOCKEROPTS) -t $(CONTAINER_REGISTRY)/ilb:$(VERSION) .

monitor-docker: ## build monitor docker image; needs VERSION
	-rm -Rf $(MONITOR_STAGE_DIR)
	mkdir -p $(MONITOR_STAGE_DIR)
	cp -R docker/monitor/rootfs/* $(MONITOR_STAGE_DIR)
	cp docker/monitor/Dockerfile.$(ARCH) $(MONITOR_STAGE_DIR)/Dockerfile
	cd $(MONITOR_STAGE_DIR); docker build $(DOCKEROPTS) -t $(CONTAINER_REGISTRY)/monitor:$(VERSION) .

monitor-agent-docker: ## build monitor agent docker image; needs VERSION
	-rm -Rf $(MONITOR_AGENT_STAGE_DIR)
	mkdir -p $(MONITOR_AGENT_STAGE_DIR)
	cp -R docker/monitor-agent/rootfs/* $(MONITOR_AGENT_STAGE_DIR)
	cp docker/monitor-agent/Dockerfile.$(ARCH) $(MONITOR_AGENT_STAGE_DIR)/Dockerfile
	cd $(MONITOR_AGENT_STAGE_DIR); docker build $(DOCKEROPTS) -t $(CONTAINER_REGISTRY)/monitor-agent:$(VERSION) .

########################
# Cluster Targets
########################

cluster-docker: ## build all cluster docker images
	make sliderule-docker
	make ilb-docker
	make monitor-docker
	make monitor-agent-docker

cluster-docker-push: ## push all cluster images to container registries (and docker compose files to S3)
	docker push $(CONTAINER_REGISTRY)/sliderule:$(VERSION)
	docker push $(CONTAINER_REGISTRY)/ilb:$(VERSION)
	docker push $(CONTAINER_REGISTRY)/monitor:$(VERSION)
	docker push $(CONTAINER_REGISTRY)/monitor-agent:$(VERSION)

cluster-deploy-candidate: ## deploy candidate public cluster
	@echo "Deploying cluster <$(PUBLIC_CLUSTER)-$(TIMESTAMP)>"
	sliderule-provisioner deploy --domain $(DOMAIN) --cluster $(PUBLIC_CLUSTER)-$(TIMESTAMP) --is_public true --node_capacity 5 --spot_capacity 5 --ttl 525600 --version latest

cluster-go-live: ## switch dns entry of public cluster
	aws cloudformation deploy \
		--stack-name 			dns \
		--template-file 		$(ROOT)/apps/provisioner/dns.yml \
		--capabilities 			CAPABILITY_NAMED_IAM \
		--region 				$(AWS_REGION) \
		--parameter-overrides 	Domain=$(DOMAIN) \
								PublicCluster=$(PUBLIC_CLUSTER) \
								PublicIp=$(PUBLIC_IP)

cluster-take-offline: ## destroy dns entry of public cluster
	aws cloudformation delete-stack --stack-name dns

cluster-direct-describe: ## directly status cluster created via cloud formation
	aws cloudformation describe-events --stack-name $(CLUSTER)-cluster

cluster-direct-destroy: ## directly destroys cluster via cloud formation
	aws cloudformation delete-stack --stack-name $(CLUSTER)-cluster
	aws cloudformation wait stack-delete-complete --stack-name $(CLUSTER)-cluster

cluster-direct-resources: ## list resources associated with cluster that are present
	aws cloudformation describe-stack-resources --stack-name $(CLUSTER)-cluster \
		--query 'StackResources[?ResourceStatus!=`DELETE_COMPLETE`].[LogicalResourceId,ResourceStatus,ResourceType]' \
		--output table

########################
# AMS Targets
########################

ams-lock: ## update dependencies of ams
	cd $(ROOT)/apps/ams && pixi update

ams-docker: ## build ams lambda container image; uses VERSION
	-rm -Rf $(AMS_STAGE_DIR)
	mkdir -p $(AMS_STAGE_DIR)/ams
	cp docker/ams/Dockerfile.aarch64 $(AMS_STAGE_DIR)/Dockerfile
	cp docker/ams/bootstrap $(AMS_STAGE_DIR)
	cp $(ROOT)/apps/ams/pixi.toml $(ROOT)/apps/ams/pixi.lock $(AMS_STAGE_DIR)
	cp $(ROOT)/apps/ams/*.py $(AMS_STAGE_DIR)/ams
	# lambda functions are arm64 (see ams.yml) regardless of the build host, and lambda rejects images with provenance attestations
	cd $(AMS_STAGE_DIR) && docker build $(DOCKEROPTS) --platform linux/arm64 --provenance=false -t $(CONTAINER_REGISTRY)/ams:$(VERSION) .

ams-docker-push: ## push ams lambda container image; uses VERSION
	docker push $(CONTAINER_REGISTRY)/ams:$(VERSION)

ams-update: ams-docker ams-docker-push ## updates the lambda ams functions; uses VERSION
	for service in $(AMS_SERVICES); do aws lambda update-function-code --function-name $(AMS_STACKNAME)-$$service --image-uri $(CONTAINER_REGISTRY)/ams:$(VERSION) > /dev/null || exit 1; done

ams-create: ams-docker ams-docker-push ## creates the lambda ams functions; uses VERSION
	aws cloudformation create-stack \
		--stack-name 	$(AMS_STACKNAME) \
		--template-body file://$(ROOT)/apps/ams/ams.yml \
		--capabilities 	CAPABILITY_NAMED_IAM CAPABILITY_AUTO_EXPAND \
		--region 		$(AWS_REGION) \
		--parameters	ParameterKey=EnvironmentVersion,ParameterValue=$(ENVVER) \
						ParameterKey=Domain,ParameterValue=$(DOMAIN) \
						ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=ProjectFolder,ParameterValue=$(PROJECT_FOLDER) \
						ParameterKey=AmsHostname,ParameterValue=$(AMS_HOSTNAME) \
						ParameterKey=CertificateArn,ParameterValue=$(CERTIFICATE_ARN) \
						ParameterKey=CorsAllowOrigins,ParameterValue=$(CORS_ALLOW_ORIGINS) \
						ParameterKey=JwtIssuer,ParameterValue=$(JWT_ISSUER) \
						ParameterKey=ImageUri,ParameterValue=$(CONTAINER_REGISTRY)/ams:$(VERSION)
	aws cloudformation wait stack-create-complete --stack-name $(AMS_STACKNAME)
	@echo "MUST RUN: sliderule-ams manifest --domain $(DOMAIN)"

ams-describe: ## status the creation/deletion of the ams functions
	aws cloudformation describe-events --stack-name $(AMS_STACKNAME)

ams-delete: ## deletes the lambda ams functions
	aws cloudformation delete-stack --stack-name $(AMS_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(AMS_STACKNAME)

ams-install: ## install extensions needed for ams tests
	cd $(ROOT)/apps/ams && pixi run python -c "import duckdb; duckdb.connect().execute('INSTALL spatial; LOAD spatial;')"

ams-test: ams-install ## run ams tests
	cd $(ROOT)/apps/ams && pixi run --locked coverage run -m pytest $(ARGS)
	cd $(ROOT)/apps/ams && pixi run --locked coverage report -m

ams-local: ## serve the ams query functions locally using S3 databases; uses PROJECT_BUCKET, PROJECT_FOLDER
	cd $(ROOT)/apps/ams && PROJECT_BUCKET=$(PROJECT_BUCKET) PROJECT_FOLDER=$(PROJECT_FOLDER) pixi run --locked python local.py

########################
# Recorder Targets
########################

recorder-create:  ## creates the lambda recorder functions
	aws cloudformation create-stack \
		--stack-name 	$(RECORDER_STACKNAME) \
		--template-body file://$(ROOT)/apps/recorder/recorder.yml \
		--capabilities 	CAPABILITY_NAMED_IAM \
		--region 		$(AWS_REGION) \
		--parameters	ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=AlertStream,ParameterValue=$(ALERT_STREAM) \
						ParameterKey=TelemetryStream,ParameterValue=$(TELEMETRY_STREAM)
	aws cloudformation wait stack-create-complete --stack-name $(RECORDER_STACKNAME)

recorder-describe: ## status the creation/deletion of the recorder functions
	aws cloudformation describe-events --stack-name $(RECORDER_STACKNAME)

recorder-delete: ## deletes the lambda recorder functions
	aws athena delete-work-group --work-group $(RECORDER_STACKNAME)-workgroup --recursive-delete-option
	aws cloudformation delete-stack --stack-name $(RECORDER_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(RECORDER_STACKNAME)

########################
# Authenticator Targets
########################

authenticator-build: ## builds the authenticator lambda package zipfile
	-rm -Rf $(AUTHENTICATOR_STAGE_DIR)
	mkdir -p $(AUTHENTICATOR_STAGE_DIR)
	cp $(ROOT)/apps/authenticator/requirements.txt $(AUTHENTICATOR_STAGE_DIR)/
	docker run --rm \
		-v $(AUTHENTICATOR_STAGE_DIR):/host \
		--user $(shell id -u):$(shell id -g) \
		--entrypoint /bin/bash \
		public.ecr.aws/lambda/python:3.13 \
		-c "pip install --target /host/package -r /host/requirements.txt"
	cp $(ROOT)/apps/authenticator/main.py $(AUTHENTICATOR_STAGE_DIR)/package/
	cp $(ROOT)/apps/authenticator/authenticator.py $(AUTHENTICATOR_STAGE_DIR)/package/
	cp $(ROOT)/apps/authenticator/github_oauth.py $(AUTHENTICATOR_STAGE_DIR)/package/
	cp $(ROOT)/apps/authenticator/edl_oauth.py $(AUTHENTICATOR_STAGE_DIR)/package/
	cd $(AUTHENTICATOR_STAGE_DIR)/package/ && zip -r -q $(AUTHENTICATOR_STAGE_DIR)/$(AUTHENTICATOR_ZIPFILE) . -x "*__pycache__*"

authenticator-create: authenticator-build  ## creates the lambda authenticator functions
	aws s3 cp $(AUTHENTICATOR_STAGE_DIR)/$(AUTHENTICATOR_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(AUTHENTICATOR_ZIPFILE)
	aws cloudformation create-stack \
		--stack-name 	$(AUTHENTICATOR_STACKNAME) \
		--template-body file://$(ROOT)/apps/authenticator/authenticator.yml \
		--capabilities 	CAPABILITY_NAMED_IAM \
		--region 		$(AWS_REGION) \
		--parameters	ParameterKey=Domain,ParameterValue=$(DOMAIN) \
						ParameterKey=AuthenticatorHostname,ParameterValue=$(AUTHENTICATOR_HOSTNAME) \
						ParameterKey=CertificateArn,ParameterValue=$(CERTIFICATE_ARN) \
						ParameterKey=TrustedRedirectHosts,ParameterValue=$(TRUSTED_REDIRECT_HOSTS) \
						ParameterKey=CorsAllowOrigins,ParameterValue=$(CORS_ALLOW_ORIGINS) \
						ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=UsersFilename,ParameterValue=$(PROJECT_FOLDER)/$(USERS_FILENAME) \
						ParameterKey=LambdaZipFile,ParameterValue=$(PROJECT_FOLDER)/$(AUTHENTICATOR_ZIPFILE)
	aws cloudformation wait stack-create-complete --stack-name $(AUTHENTICATOR_STACKNAME)

authenticator-describe: ## status the creation/deletion of the authenticator functions
	aws cloudformation describe-events --stack-name $(AUTHENTICATOR_STACKNAME)

authenticator-output: ## get the outputs from the creation of the authenticator stack
	aws cloudformation describe-stacks --stack-name $(AUTHENTICATOR_STACKNAME) --output text

authenticator-delete: ## deletes the lambda authenticator functions
	aws s3 rm s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(AUTHENTICATOR_ZIPFILE)
	aws cloudformation delete-stack --stack-name $(AUTHENTICATOR_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(AUTHENTICATOR_STACKNAME)

authenticator-update: authenticator-build ## updates the lambda authenticator functions
	aws s3 cp $(AUTHENTICATOR_STAGE_DIR)/$(AUTHENTICATOR_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(AUTHENTICATOR_ZIPFILE)
	aws lambda update-function-code --function-name $(AUTHENTICATOR_STACKNAME)-gateway --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(AUTHENTICATOR_ZIPFILE)

authenticator-logs:
	aws logs tail /aws/lambda/$(AUTHENTICATOR_STACKNAME)-gateway --since 2h --format short

authenticator-test: ## run authenticator tests (against a fake AWS and GitHub; needs no credentials)
	cd $(ROOT)/apps/authenticator && pixi run --locked coverage run -m pytest $(ARGS)
	cd $(ROOT)/apps/authenticator && pixi run --locked coverage report -m

########################
# Provisioner Targets
########################

provisioner-build: ## create the provisioner lambda zipfile
	-rm -Rf $(PROVISIONER_STAGE_DIR)
	mkdir -p $(PROVISIONER_STAGE_DIR)
	cp $(ROOT)/apps/provisioner/requirements.txt $(PROVISIONER_STAGE_DIR)/
	docker run --rm \
		-v $(PROVISIONER_STAGE_DIR):/host \
		--user $(shell id -u):$(shell id -g) \
		--entrypoint /bin/bash \
		public.ecr.aws/lambda/python:3.13 \
		-c "pip install --target /host/package -r /host/requirements.txt"
	cp $(ROOT)/apps/provisioner/provisioner.py $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/scheduler.py $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/cluster.yml $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/userasg.yml $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/testrunner.yml $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/ilb.sh $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/monitor.sh $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/node.sh $(PROVISIONER_STAGE_DIR)/package/
	cp $(ROOT)/apps/provisioner/test.sh $(PROVISIONER_STAGE_DIR)/package/
	cd $(PROVISIONER_STAGE_DIR)/package/ && zip -r -q $(PROVISIONER_STAGE_DIR)/$(PROVISIONER_ZIPFILE) . -x "*__pycache__*"

provisioner-create: provisioner-build ## creates the lambda provisioner functions
	aws s3 cp $(PROVISIONER_STAGE_DIR)/$(PROVISIONER_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)
	aws cloudformation create-stack \
		--stack-name 	$(PROVISIONER_STACKNAME) \
		--template-body file://$(ROOT)/apps/provisioner/provisioner.yml \
		--capabilities 	CAPABILITY_NAMED_IAM \
		--region 		$(AWS_REGION) \
		--parameters	ParameterKey=EnvironmentVersion,ParameterValue=$(ENVVER) \
						ParameterKey=Domain,ParameterValue=$(DOMAIN) \
						ParameterKey=PublicCluster,ParameterValue=$(PUBLIC_CLUSTER) \
						ParameterKey=ProvisionerHostname,ParameterValue=$(PROVISIONER_HOSTNAME) \
						ParameterKey=JwtIssuer,ParameterValue=$(JWT_ISSUER) \
						ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=ProjectFolder,ParameterValue=$(PROJECT_FOLDER) \
						ParameterKey=ProjectPublicBucket,ParameterValue=$(PROJECT_PUBLIC_BUCKET) \
						ParameterKey=ContainerRegistry,ParameterValue=$(CONTAINER_REGISTRY) \
						ParameterKey=CorsAllowOrigins,ParameterValue=$(CORS_ALLOW_ORIGINS) \
						ParameterKey=CertificateArn,ParameterValue=$(CERTIFICATE_ARN) \
						ParameterKey=AlertStream,ParameterValue=$(ALERT_STREAM) \
						ParameterKey=TelemetryStream,ParameterValue=$(TELEMETRY_STREAM) \
						ParameterKey=SupportEmail,ParameterValue=$(SUPPORT_EMAIL) \
						ParameterKey=LambdaZipFile,ParameterValue=$(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)
	aws cloudformation wait stack-create-complete --stack-name $(PROVISIONER_STACKNAME)

provisioner-describe: ## status the creation/deletion of the provisioner functions
	aws cloudformation describe-events --stack-name $(PROVISIONER_STACKNAME)

provisioner-delete: ## deletes the lambda provisioner functions
	aws s3 rm s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)
	aws cloudformation delete-stack --stack-name $(PROVISIONER_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(PROVISIONER_STACKNAME)

provisioner-update: provisioner-build ## updates the lambda provisioner functions
	aws s3 cp $(PROVISIONER_STAGE_DIR)/$(PROVISIONER_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)
	aws lambda update-function-code --function-name $(PROVISIONER_STACKNAME)-gateway --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)
#	aws lambda update-function-code --function-name $(PROVISIONER_STACKNAME)-schedule --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)
#	aws lambda update-function-code --function-name $(PROVISIONER_STACKNAME)-destroy --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(PROVISIONER_ZIPFILE)

provisioner-logs: ## display logs for recent provisioner invocations
	aws logs tail /aws/lambda/$(PROVISIONER_STACKNAME)-gateway --since 2h --format short

provisioner-test: ## run provisioner tests (against a fake AWS; needs no credentials)
	cd $(ROOT)/apps/provisioner && pixi run --locked coverage run -m pytest $(ARGS)
	cd $(ROOT)/apps/provisioner && pixi run --locked coverage report -m

########################
# Runner Targets
########################

runner-build: ## create the runner lambda zipfile
	-rm -Rf $(RUNNER_STAGE_DIR)
	mkdir -p $(RUNNER_STAGE_DIR)
	cp $(ROOT)/apps/runner/requirements.txt $(RUNNER_STAGE_DIR)/
	docker run --rm \
		-v $(RUNNER_STAGE_DIR):/host \
		--user $(shell id -u):$(shell id -g) \
		--entrypoint /bin/bash \
		public.ecr.aws/lambda/python:3.13 \
		-c "pip install --target /host/package -r /host/requirements.txt"
	cp $(ROOT)/apps/runner/runner.py $(RUNNER_STAGE_DIR)/package/
	cd $(RUNNER_STAGE_DIR)/package/ && zip -r -q $(RUNNER_STAGE_DIR)/$(RUNNER_ZIPFILE) . -x "*__pycache__*"

runner-create: runner-build ## creates the lambda runner functions
	aws s3 cp $(RUNNER_STAGE_DIR)/$(RUNNER_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(RUNNER_ZIPFILE)
	aws cloudformation create-stack \
		--stack-name 	$(RUNNER_STACKNAME) \
		--template-body file://$(ROOT)/apps/runner/runner.yml \
		--capabilities 	CAPABILITY_NAMED_IAM CAPABILITY_AUTO_EXPAND \
		--region 		$(AWS_REGION) \
		--parameters	ParameterKey=EnvironmentVersion,ParameterValue=$(ENVVER) \
						ParameterKey=Domain,ParameterValue=$(DOMAIN) \
						ParameterKey=RunnerHostname,ParameterValue=$(RUNNER_HOSTNAME) \
						ParameterKey=JwtIssuer,ParameterValue=$(JWT_ISSUER) \
						ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=ProjectFolder,ParameterValue=$(PROJECT_FOLDER) \
						ParameterKey=ProjectPublicBucket,ParameterValue=$(PROJECT_PUBLIC_BUCKET) \
						ParameterKey=ContainerRegistry,ParameterValue=$(CONTAINER_REGISTRY) \
						ParameterKey=CorsAllowOrigins,ParameterValue=$(CORS_ALLOW_ORIGINS) \
						ParameterKey=CertificateArn,ParameterValue=$(CERTIFICATE_ARN) \
						ParameterKey=AlertStream,ParameterValue=$(ALERT_STREAM) \
						ParameterKey=TelemetryStream,ParameterValue=$(TELEMETRY_STREAM) \
						ParameterKey=SupportEmail,ParameterValue=$(SUPPORT_EMAIL) \
						ParameterKey=LambdaZipFile,ParameterValue=$(PROJECT_FOLDER)/$(RUNNER_ZIPFILE)
	aws cloudformation wait stack-create-complete --stack-name $(RUNNER_STACKNAME)

runner-describe: ## status the creation/deletion of the runner functions
	aws cloudformation describe-events --stack-name $(RUNNER_STACKNAME)

runner-delete: ## deletes the lambda runner functions
	- aws batch update-job-queue --job-queue $(RUNNER_STACKNAME)-urgent-job-queue --state DISABLED
	- aws batch update-job-queue --job-queue $(RUNNER_STACKNAME)-default-job-queue --state DISABLED
	- aws batch update-job-queue --job-queue $(RUNNER_STACKNAME)-background-job-queue --state DISABLED
	aws s3 rm s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(RUNNER_ZIPFILE)
	aws cloudformation delete-stack --stack-name $(RUNNER_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(RUNNER_STACKNAME)

runner-update: runner-build ## updates the lambda runner functions
	aws s3 cp $(RUNNER_STAGE_DIR)/$(RUNNER_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(RUNNER_ZIPFILE)
	aws lambda update-function-code --function-name $(RUNNER_STACKNAME)-gateway --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(RUNNER_ZIPFILE)

runner-logs: ## display logs from recent runner invocations
	aws logs tail /aws/lambda/$(RUNNER_STACKNAME)-gateway --since 2h --format short

runner-test: ## run runner tests (against a fake AWS; needs no credentials)
	cd $(ROOT)/apps/runner && pixi run --locked coverage run -m pytest $(ARGS)
	cd $(ROOT)/apps/runner && pixi run --locked coverage report -m

########################
# PySR Targets
########################

pysr-lock: ## update dependencies of pysr
	cd $(ROOT)/apps/pysr && pixi update

pysr-docker: ## build pysr docker image; uses VERSION
	-rm -Rf $(PYSR_STAGE_DIR)
	mkdir -p $(PYSR_STAGE_DIR)
	cp docker/pysr/Dockerfile.$(ARCH) $(PYSR_STAGE_DIR)/Dockerfile
	cp $(ROOT)/apps/pysr/pixi.toml $(ROOT)/apps/pysr/pixi.lock $(PYSR_STAGE_DIR)
	cp $(ROOT)/apps/pysr/job_runner.py $(PYSR_STAGE_DIR)
	rsync -a $(PYTHON_CLIENT_DIR) $(PYSR_STAGE_DIR) --exclude build --exclude .pytest_cache --exclude sliderule.egg-info --exclude __pycache__ --exclude .pixi
	cd $(PYSR_STAGE_DIR) && docker build $(DOCKEROPTS) -t $(CONTAINER_REGISTRY)/pysr:$(VERSION) .

pysr-docker-push: ## push pysr docker image; uses VERSION
	docker push $(CONTAINER_REGISTRY)/pysr:$(VERSION)

########################
# Certbot Targets
########################

certbot-build: ## create the certbot lambda zipfile
	-rm -Rf $(CERTBOT_STAGE_DIR)
	mkdir -p $(CERTBOT_STAGE_DIR)
	docker run --rm \
		-v $(CERTBOT_STAGE_DIR):/host \
		--user $(shell id -u):$(shell id -g) \
		--entrypoint /bin/bash \
		public.ecr.aws/lambda/python:3.13 \
		-c "pip install --target /host/package certbot certbot-dns-route53"
	cp $(ROOT)/apps/certbot/main.py $(CERTBOT_STAGE_DIR)/package/
	cd $(CERTBOT_STAGE_DIR)/package/ && zip -r -q $(CERTBOT_STAGE_DIR)/$(CERTBOT_ZIPFILE) . -x "*__pycache__*"

certbot-create: certbot-build ## creates the lambda certbot function
	aws s3 cp $(CERTBOT_STAGE_DIR)/$(CERTBOT_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(CERTBOT_ZIPFILE)
	aws cloudformation create-stack \
		--stack-name 	$(CERTBOT_STACKNAME) \
		--template-body file://$(ROOT)/apps/certbot/certbot.yml \
		--capabilities 	CAPABILITY_NAMED_IAM \
		--region 		$(AWS_REGION) \
		--parameters 	ParameterKey=Domain,ParameterValue=$(DOMAIN) \
						ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=ProjectFolder,ParameterValue=$(PROJECT_FOLDER) \
						ParameterKey=HostedZoneId,ParameterValue=$(HOSTED_ZONE_ID) \
						ParameterKey=LambdaZipFile,ParameterValue=$(PROJECT_FOLDER)/$(CERTBOT_ZIPFILE)
	aws cloudformation wait stack-create-complete --stack-name $(CERTBOT_STACKNAME)

certbot-describe: ## status the creation/deletion of the certbot function
	aws cloudformation describe-events --stack-name $(CERTBOT_STACKNAME)

certbot-delete: ## deletes the lambda certbot function
	aws s3 rm s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(CERTBOT_ZIPFILE)
	aws cloudformation delete-stack --stack-name $(CERTBOT_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(CERTBOT_STACKNAME)

########################
# Email Targets
########################

email-build: ## create the email lambda zipfile
	-rm -Rf $(EMAIL_STAGE_DIR)
	mkdir -p $(EMAIL_STAGE_DIR)
	cp $(ROOT)/apps/email/requirements.txt $(EMAIL_STAGE_DIR)/
	docker run --rm \
		-v $(EMAIL_STAGE_DIR):/host \
		--user $(shell id -u):$(shell id -g) \
		--entrypoint /bin/bash \
		public.ecr.aws/lambda/python:3.13 \
		-c "pip install --target /host/package -r /host/requirements.txt"
	cp $(ROOT)/apps/email/mail.py $(EMAIL_STAGE_DIR)/package/
	cp $(ROOT)/apps/email/handler.py $(EMAIL_STAGE_DIR)/package/
	cd $(EMAIL_STAGE_DIR)/package/ && zip -r -q $(EMAIL_STAGE_DIR)/$(EMAIL_ZIPFILE) . -x "*__pycache__*"

email-create: email-build ## creates the lambda email functions
	aws s3 cp $(EMAIL_STAGE_DIR)/$(EMAIL_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(EMAIL_ZIPFILE)
	aws cloudformation create-stack \
		--stack-name 	$(EMAIL_STACKNAME) \
		--template-body file://$(ROOT)/apps/email/email.yml \
		--capabilities 	CAPABILITY_NAMED_IAM \
		--region 		$(AWS_REGION) \
		--parameters    ParameterKey=SupportEmail,ParameterValue=$(SUPPORT_EMAIL) \
						ParameterKey=UsersEmail,ParameterValue=$(USERS_EMAIL) \
						ParameterKey=UsersFilename,ParameterValue=$(PROJECT_FOLDER)/$(USERS_FILENAME) \
						ParameterKey=ProjectBucket,ParameterValue=$(PROJECT_BUCKET) \
						ParameterKey=LambdaZipFile,ParameterValue=$(PROJECT_FOLDER)/$(EMAIL_ZIPFILE)
	aws cloudformation wait stack-create-complete --stack-name $(EMAIL_STACKNAME)
	aws ses set-active-receipt-rule-set --rule-set-name $(EMAIL_STACKNAME)-ruleset

email-describe: ## status the creation/deletion of the email functions
	aws cloudformation describe-events --stack-name $(EMAIL_STACKNAME)

email-delete: ## deletes the lambda email functions
	-aws ses set-active-receipt-rule-set --region $(AWS_REGION)
	aws s3 rm s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(EMAIL_ZIPFILE)
	aws cloudformation delete-stack --stack-name $(EMAIL_STACKNAME)
	aws cloudformation wait stack-delete-complete --stack-name $(EMAIL_STACKNAME)

email-update: email-build ## updates the lambda email functions
	aws s3 cp $(EMAIL_STAGE_DIR)/$(EMAIL_ZIPFILE) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(EMAIL_ZIPFILE)
	aws lambda update-function-code --function-name $(EMAIL_STACKNAME)-support --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(EMAIL_ZIPFILE)
	aws lambda update-function-code --function-name $(EMAIL_STACKNAME)-users --s3-bucket $(PROJECT_BUCKET) --s3-key $(PROJECT_FOLDER)/$(EMAIL_ZIPFILE)

email-support-logs: ## display logs for recent support email invocations
	aws logs tail /aws/lambda/$(EMAIL_STACKNAME)-support --since 2h --format short

email-users-logs: ## display logs for recent users email invocations
	aws logs tail /aws/lambda/$(EMAIL_STACKNAME)-users --since 2h --format short

email-test: ## run email tests
	cd $(ROOT)/apps/email && \
	SUPPORT_EMAIL=$(SUPPORT_EMAIL) \
	USERS_EMAIL=$(USERS_EMAIL) \
	PROJECT_BUCKET=$(PROJECT_BUCKET) \
	USERS_FILENAME=$(PROJECT_BUCKET)/$(USERS_FILENAME) \
	S3_PREFIX="test/" \
	AWS_DEFAULT_REGION=$(AWS_REGION) \
	pixi run --locked coverage run -m pytest $(ARGS)
	cd $(ROOT)/apps/email && pixi run --locked coverage report -m

########################
# Documentation Targets
########################

documentation-lock: ## create lock file for pixi enviroment
	cd $(DOCUMENTATION_SOURCE_DIR) && pixi update

documentation-prep: ## create environment for building documentation
	rm -Rf $(DOCUMENTATION_STAGE_DIR)
	mkdir -p $(DOCUMENTATION_STATIC_DIR)
	rsync -a $(DOCUMENTATION_SOURCE_DIR)/ $(DOCUMENTATION_STAGE_DIR) --exclude _build --exclude api_reference --exclude .pixi --exclude pixi.toml --exclude pixi.lock --exclude .gitattributes
	sed -i 's/$${VERSION}/$(shell cat $(PYTHON_CLIENT_DIR)/version.txt)/' $(DOCUMENTATION_STAGE_DIR)/index.md
	cp $(PYTHON_EXAMPLES_DIR)/* $(DOCUMENTATION_STATIC_DIR)
	cp $(DOCUMENTATION_ASSET_DIR)/* $(DOCUMENTATION_STATIC_DIR)

documentation-build: ## generate the static html with myst
	cd $(DOCUMENTATION_STAGE_DIR) && $(DOCUMENTATION_PIXI_RUN) python gen_api_reference.py
	cd $(DOCUMENTATION_STAGE_DIR) && $(DOCUMENTATION_PIXI_RUN) myst build --html
	# myst bakes the local dev server origin into robots.txt, sitemap.xml, and the page payloads; rewrite it to the published domain
	grep -rl 'http://localhost:3000' $(DOCUMENTATION_HTML_DIR) | xargs -r sed -i 's|http://localhost:3000|https://$(DOCUMENTATION_HOSTNAME)|g'

documentation-openapi: ## render each bundled openapi spec to html with redocly (requires documentation-build to run first)
	mkdir -p $(DOCUMENTATION_OPENAPI_DIR)
	@openapi_dir=$(INSTALLDIR)/etc/sliderule/openapi; \
	for spec_dir in $$openapi_dir/*/; do \
	  name=$$(basename $$spec_dir); \
	  if [ ! -f $$openapi_dir/$$name.json ]; then \
	    echo "skipping $$name: no bundled spec, run 'make $$name-openapi' first"; \
	    continue; \
	  fi; \
	  npx --yes @redocly/cli build-docs $$openapi_dir/$$name.json --output $(DOCUMENTATION_OPENAPI_DIR)/$$name.html; \
	  sed -i 's/Redoc\.hydrate(__redoc_state, container)/Redoc.init(__redoc_state.spec.data, __redoc_state.options || {}, container)/' $(DOCUMENTATION_OPENAPI_DIR)/$$name.html; \
	done
	cp -R $(DOCUMENTATION_OPENAPI_DIR) $(DOCUMENTATION_HTML_DIR)/openapi

documentation: openapi ## generate the static documentation (uses the docs/pixi.toml environment, requires `sliderule` to be built)
	make documentation-lock
	make documentation-prep
	make documentation-build
	make documentation-openapi

documentation-run: ## locally run the documentation
	cd $(DOCUMENTATION_HTML_DIR) && $(DOCUMENTATION_PIXI_RUN) python -m http.server 8000

documentation-live-update: ## update the documentation in the S3 bucket and invalidate the CloudFront cache
	aws s3 sync $(DOCUMENTATION_HTML_DIR) s3://$(PROJECT_WEBSITE_BUCKET) --delete
	aws cloudfront create-invalidation --distribution-id $(DISTRIBUTION_ID) --paths "/*"

documentation-create: ## create documentation stack
	aws cloudformation create-stack \
		--stack-name 	$(DOCUMENTATION_STACKNAME) \
		--template-body file://$(ROOT)/docs/cloudfront/documentation.yml \
		--capabilities 	CAPABILITY_NAMED_IAM \
		--region 		us-east-1 \
		--parameters 	ParameterKey=Domain,ParameterValue=$(DOMAIN) \
						ParameterKey=DocumentationHostname,ParameterValue=$(DOCUMENTATION_HOSTNAME) \
						ParameterKey=HostedZoneId,ParameterValue=$(HOSTED_ZONE_ID) \
						ParameterKey=ProjectWebsiteBucket,ParameterValue=$(PROJECT_WEBSITE_BUCKET)
	aws cloudformation wait stack-create-complete --region us-east-1 --stack-name $(DOCUMENTATION_STACKNAME)

documentation-describe: ## status the creation/deletion of the documentation
	aws cloudformation describe-events --region us-east-1 --stack-name $(DOCUMENTATION_STACKNAME)

documentation-delete: ## deletes the documentation stack
	aws cloudformation delete-stack --region us-east-1 --stack-name $(DOCUMENTATION_STACKNAME)
	- aws cloudformation wait stack-delete-complete --region us-east-1 --stack-name $(DOCUMENTATION_STACKNAME)
	aws cloudformation delete-stack --region us-east-1 --stack-name $(DOCUMENTATION_STACKNAME) --retain-resources WebsiteBucketPolicy
	aws cloudformation wait stack-delete-complete --region us-east-1 --stack-name $(DOCUMENTATION_STACKNAME)
	aws s3api delete-bucket-policy --bucket $(PROJECT_WEBSITE_BUCKET)

########################
# Release Target
########################

release: ## tag and release sliderule; needs RELEASE
	echo $(RELEASE) > $(ROOT)/version.txt
	git add $(ROOT)/targets/slideruleearth/docker/sliderule/libdep-${ARCH}.lock
	git add $(ROOT)/apps/ams/pixi.lock
	git add $(ROOT)/apps/pysr/pixi.lock
	git add $(ROOT)/version.txt
	git commit -m "Version $(RELEASE)"
	git tag -a $(RELEASE) -m "Version $(RELEASE)"
	git push --tags && git push
	gh release create $(RELEASE) -t $(RELEASE) --notes "see https://docs.slideruleearth.io/developer-guide/release-notes/"
	make python-publish
	make cli-publish
	make ams-docker VERSION=latest
	make ams-docker-push VERSION=latest
	make pysr-docker VERSION=latest
	make pysr-docker-push VERSION=latest
	make cluster-docker VERSION=latest
	make cluster-docker-push VERSION=latest

release-full: sliderule-buildenv-docker ams-lock pysr-lock release ## full release including updating all environments; needs RELEASE

########################
# Clean Up Targets
########################

docker-clean: ## clean out old version of docker images; needs VERSION
	- docker image rm $(CONTAINER_REGISTRY)/sliderule:$(VERSION)
	- docker image rm $(CONTAINER_REGISTRY)/ilb:$(VERSION)
	- docker image rm $(CONTAINER_REGISTRY)/monitor:$(VERSION)
	- docker image rm $(CONTAINER_REGISTRY)/monitor-agent:$(VERSION)
	- docker image rm $(CONTAINER_REGISTRY)/ams:$(VERSION)
	- docker system prune -f

PIXI_MANIFESTS = $(PYTHON_CLIENT_DIR)/pyproject.toml $(DOCUMENTATION_SOURCE_DIR)/pixi.toml $(wildcard $(ROOT)/apps/*/pixi.toml)
pixiclean: ## remove the installed pixi environments in the repository (reinstalled from the lock files on next use)
	for manifest in $(PIXI_MANIFESTS); do pixi clean --manifest-path $$manifest || exit 1; done

distclean: ## fully remove all non-version controlled files and directories
	- rm -Rf $(BUILD)
	- rm -Rf $(STAGE)
	- cd $(ROOT)/docs && ./clean.sh
	- cd $(PYTHON_CLIENT_DIR) && ./clean.sh
	- cd $(NODEJS_CLIENT_DIR) && ./clean.sh
	- cd $(ROOT)/apps/ams && ./clean.sh
	- find $(ROOT) -name ".cookies" -exec rm {} \;
	- rm -f utilities/report.pdf
	- rm -f utilities/report.xml

########################
# Help Targets
########################

update-cf-env: ## update cloud formation environment for public deployment
	aws s3 cp /data/docker-compose-v5.5.1 s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/
	aws s3 cp /data/$(USERS_FILENAME) s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/
	aws s3 cp /data/3dep.db s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/atl03.db s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/atl13r7.db s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/atl24r3.db s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/casals1b.db s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/casals1b.geojson s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/is2gt.db s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/
	aws s3 cp /data/ATL24_Mask_v5_Raster.tif s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/server/
	aws s3 cp /data/cop_rep_ANNUAL_meanRI_d00.tif s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/server/

init-dev-env: ## one-time setup of development environment for running locally
	mkdir -p /data
	aws s3 cp s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/server/ /data/ --recursive
	aws s3 cp s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/ams/ /data/ --recursive
	mkdir -p /etc/haproxy/pem
	curl $(JWT_ISSUER)/auth/pem > /etc/haproxy/pem/pubkey.pem
	mkdir -p /etc/ssl/private
	aws s3 cp s3://$(PROJECT_BUCKET)/$(PROJECT_FOLDER)/$(DOMAIN).pem /etc/ssl/private/$(DOMAIN).pem

install-node: ## setup node environment (needed to OpenAPI specification documentation)
	curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
	nvm install 22
	nvm alias default 22
	npm install -g @redocly/cli

compose-%: ## (re)start a docker container in the background
	docker compose -p cluster up -d --force-recreate $*

environment: ## echo the environment variables
	@echo INSTALLDIR: $(INSTALLDIR)
	@echo PROJECT_BUCKET: $(PROJECT_BUCKET)
	@echo PROJECT_FOLDER: $(PROJECT_FOLDER)
	@echo PROJECT_PUBLIC_BUCKET: $(PROJECT_PUBLIC_BUCKET)
	@echo PROJECT_WEBSITE_BUCKET: $(PROJECT_WEBSITE_BUCKET)
	@echo AWS_ACCOUNT: $(AWS_ACCOUNT)
	@echo AWS_REGION: $(AWS_REGION)
	@echo CONTAINER_REGISTRY: $(CONTAINER_REGISTRY)
	@echo IPV4: $(IPV4)
	@echo ENVVER: $(ENVVER)
	@echo ARCH: $(ARCH)
	@echo DOMAIN: $(DOMAIN)
	@echo CLUSTER: $(CLUSTER)
	@echo VERSION: $(VERSION)
	@echo DOCKEROPTS: $(DOCKEROPTS)
	@echo USERCFG: $(USERCFG)
	@echo RUNNER: $(RUNNER)
	@echo DEBUG_CFG: $(DEBUG_CFG)
	@echo RELEASE_CFG: $(RELEASE_CFG)
	@echo BASE_DOMAIN: $(BASE_DOMAIN)

help: ## That's me!
	@grep -E '^[a-zA-Z_-].+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-30s\033[0m %s\n", $$1, $$2}'
