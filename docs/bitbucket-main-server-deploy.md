# Bitbucket Pipeline Deployment

This repo deploys `main_server` with this flow:

- Pull request to `main`: run unit checks and build the Docker image.
- Push or merge to `development`: run unit checks and build the Docker image.
- Merge to `main`: run unit checks, build and push the Docker image, then deploy it to the server.

Deployment from an open pull request is intentionally avoided. The server updates only after the PR is merged into `main`.

## 1. Create Docker Hub Account

1. Create a Docker account at https://hub.docker.com/.
2. Create a repository named `bugsy-server`.
3. The image name should be:

   ```bash
   your-dockerhub-user/bugsy-server
   ```

4. Create a Docker Hub access token and use that token as the pipeline password. Do not use your normal Docker account password in Bitbucket.

Docker references:

- https://docs.docker.com/accounts/create-account/
- https://docs.docker.com/security/for-developers/access-tokens/

## 2. Prepare The Server

Install Docker and the Docker Compose plugin on the server.

For Ubuntu:

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-plugin
sudo usermod -aG docker "$USER"
newgrp docker
```

Create the deploy directory:

```bash
sudo mkdir -p /opt/bugsy/main_server
sudo chown -R "$USER:$USER" /opt/bugsy
```

Log in to Docker Hub on the server. This is required if the Docker Hub repo is private.

```bash
docker login -u your-dockerhub-user
```

Create the external network used by Compose:

```bash
docker network create bugsy_net
```

Create the runtime env file:

```bash
cp main_server/.env.example /opt/bugsy/main_server/.env
nano /opt/bugsy/main_server/.env
```

Set real values for at least:

```bash
DB_PASSWORD=...
OPEN_AI_KEY=...
OPEN_AI_MODEL=...
AUTH_REFRESH_TOKEN_URL=...
PG_ADMIN_PASS=...
```

The deployment script updates these values automatically on every `main` deploy:

```bash
DOCKER_IMAGE=...
IMAGE_TAG=...
```

## 3. Configure Bitbucket Variables

In Bitbucket, go to:

`Repository settings > Pipelines > Repository variables`

Add these secured variables:

```bash
DOCKER_USERNAME=your-dockerhub-user
DOCKER_PASSWORD=your-dockerhub-access-token
DOCKER_IMAGE=your-dockerhub-user/bugsy-server
```

Then go to:

`Repository settings > Pipelines > Deployments > production`

Add:

```bash
DEPLOY_HOST=your-server-ip-or-hostname
DEPLOY_USER=your-ssh-user
DEPLOY_PATH=/opt/bugsy/main_server
```

Bitbucket references:

- https://support.atlassian.com/bitbucket-cloud/docs/variables-in-pipelines/
- https://support.atlassian.com/bitbucket-cloud/docs/set-up-bitbucket-deployments/

## 4. Configure SSH From Bitbucket To Server

In Bitbucket, go to:

`Repository settings > Pipelines > SSH keys`

1. Generate or add an SSH key.
2. Copy the public key.
3. Add it to the server:

   ```bash
   mkdir -p ~/.ssh
   nano ~/.ssh/authorized_keys
   chmod 700 ~/.ssh
   chmod 600 ~/.ssh/authorized_keys
   ```

4. In Bitbucket SSH keys settings, add the server under known hosts.

Bitbucket SSH reference:

- https://support.atlassian.com/bitbucket-cloud/docs/set-up-pipelines-ssh-keys-on-linux/

## 5. First Deploy

1. Push `bitbucket-pipelines.yml`, `main_server/docker-compose.prod.yml`, `main_server/.env.example`, and `scripts/deploy-main-server.sh`.
2. Open a PR from `development` to `main`.
3. Confirm the PR pipeline passes.
4. Merge the PR to `main`.
5. The `main` branch pipeline will push the image and deploy it.

Check the server:

```bash
cd /opt/bugsy/main_server
docker compose ps
docker compose logs -f app
```

Health check:

```bash
curl http://localhost:8091/health
```

## 6. Rollback

Use a previous commit SHA as the image tag:

```bash
cd /opt/bugsy/main_server
sed -i.bak 's/^IMAGE_TAG=.*/IMAGE_TAG=previous-commit-sha/' .env
docker compose pull app
docker compose up -d
```
