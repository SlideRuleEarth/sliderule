#!/bin/bash
export HOME=/root
export USER=root
export AWS_DEFAULT_REGION=$AWS_REGION

#
# System Dependencies
#
dnf update -y
dnf install -y git make rsync wget docker

#
# Configure Docker
#
systemctl enable docker
systemctl start docker
usermod -aG docker ec2-user
aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $CONTAINER_REGISTRY

#
# Install Docker Compose V2
#
aws s3 cp s3://$PROJECT_BUCKET/$PROJECT_FOLDER/docker-compose-v5.5.1 /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose
mkdir -p /usr/local/lib/docker/cli-plugins
ln -s /usr/local/bin/docker-compose /usr/local/lib/docker/cli-plugins/docker-compose

#
# ILB
#
mkdir -p /etc/ssl/private
aws s3 cp s3://$PROJECT_BUCKET/$PROJECT_FOLDER/$DOMAIN.pem /etc/ssl/private/$DOMAIN.pem

#
# Data
#
mkdir -p /data/
aws s3 cp s3://$PROJECT_BUCKET/$PROJECT_FOLDER/server/ /data/ --recursive

#
# Install Pixi
#
curl -fsSL https://pixi.sh/install.sh | PIXI_VERSION=v0.85.0 bash
export PATH="$HOME/.pixi/bin:$PATH"

#
# Setup and Clone SlideRule Repository
#
docker pull $CONTAINER_REGISTRY/sliderule-buildenv:latest
git clone https://github.com/SlideRuleEarth/sliderule.git
cd /sliderule
git checkout $BRANCH
cd /sliderule/targets/slideruleearth

#
# Configure Logging
#
exec > /testrunner.log 2>&1

#
# Build and Run Self Tests
#
make build CONFIG=debug BUILD_CMD="sh -c \"cd /sliderule/targets/slideruleearth && make config-debug && make && make selftest\""

#
# Setup Environment
#
make cluster-docker
docker compose up -d ilb
eval "$(aws configure export-credentials --format env)"

#
# SlideRule PyTests
#
make ams-test
make authenticator-test
make provisioner-test
make runner-test
make local-test RUN_VIA_DOCKER=1

#
# Record of Run
#
aws s3 cp /testrunner.log s3://$PROJECT_BUCKET/testrunner/$BRANCH-$DEPLOY_DATE-testrunner.log
cd /sliderule/apps/provisioner
/root/.pixi/bin/pixi run --locked python utils/testrunner_report.py --testfile $BRANCH-$DEPLOY_DATE-testrunner.log --testdir s3://$PROJECT_BUCKET/testrunner --branch $BRANCH --output /tmp/$BRANCH-summary.json
aws s3 cp /tmp/$BRANCH-summary.json s3://$PROJECT_BUCKET/testrunner/$BRANCH-summary.json
