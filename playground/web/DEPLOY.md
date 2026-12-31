# Deploy DataForge in Azure

Deploy hosted DataForge services only in the existing Azure account and
subscription configured as `PLAYGROUND_AZURE_SUBSCRIPTION_ID` in GitHub Actions.
Use that subscription for previews, production and rollback. Cloudflare
Pages, Wrangler and the Hugging Face Space hosting workflow are retired
deployment paths.

Azure Container Apps serves the Playground, API, and MkDocs site from one
origin. GitHub-hosted Actions builds the image from
`playground/api/Dockerfile`, starts it, and checks the
browser download with the candidate CLI. Pushes can build and verify the
image without registry access. For separately authorized publication, dispatch
`Publish verified Playground image` on `main` with the full approved SHA as
`revision`. It verifies a fresh build and transfers that exact image to a
dedicated job which pushes to the registry and records its immutable digest.
The Docs workflow builds MkDocs in strict mode. Changes to the site also trigger
the container workflow. Roll out the verified image to publish the updated docs.

## Release an image

Only the manual publication job uses an Azure federated identity with
push access to the dedicated registry. The app uses its own managed identity for
pull access. The service runs on Consumption in East US 2 with a scale range
of zero to one replica. The rollout uses the digest from the
`verified-playground-image` artifact. The commands resolve and explicitly
use the repository's configured subscription.

```powershell
$subscription = gh variable get PLAYGROUND_AZURE_SUBSCRIPTION_ID --repo praneshrajan15/dataforge
if ($LASTEXITCODE -ne 0 -or -not $subscription) { throw 'Azure subscription is unavailable' }
$appGroup = 'rg-dataforge-playground'
$appName = 'dataforge-playground'
$origin = 'https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io'
$revision = 'commit-sha-recorded-by-the-workflow'
$image = 'dataforgeplayground04870c41.azurecr.io/playground@sha256:verified-digest'

az containerapp show --subscription $subscription -g $appGroup -n $appName `
  --query '{ready:properties.latestReadyRevisionName, image:properties.template.containers[0].image}' -o json
az containerapp update --subscription $subscription -g $appGroup -n $appName --image $image `
  --set-env-vars "DATAFORGE_BUILD_SHA=$revision" "DATAFORGE_PLAYGROUND_ORIGINS=$origin"
```

For the first deployment only, enable external HTTPS ingress and set the target
port to `7860` after the verified image is installed. Keep the displayed previous
revision and digest when updating an existing deployment.

## Verify and roll back

Dispatch `Manually verify public Playground` on `main` with `public_origin` set to the HTTPS
origin. The workflow checks the health response against the source commit,
opens the mission page from the docs home, checks the decision link, and
tests the two-edit handoff through the public browser and the published CLI. It
also verifies that one changed cell holds the whole batch and that undo restores
the original local fixture. Only the bundled synthetic dataset is used.

Dispatch `Playground monitor` for an independent endpoint and origin check. The
scheduled monitor checks the public route periodically. The canonical
[Playground](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/playground/)
uses a same-origin runtime configuration and no cross-origin browser backend.

If the smoke fails after a revision switch, list prior revisions and inspect
recent logs before restoring the preceding verified digest and its
`DATAFORGE_BUILD_SHA` with the update command, then repeat the smoke:

```powershell
# Confirm health endpoint directly
Invoke-RestMethod "$origin/health"

# List recent revisions and their images
az containerapp revision list --subscription $subscription -g $appGroup -n $appName `
  --query "[].{name:name, active:properties.active, created:properties.createdTime, image:properties.template.containers[0].image}" -o table

# Tail recent container logs (replace <revision-name> if targeting an older revision)
az containerapp logs show --subscription $subscription -g $appGroup -n $appName --tail 50
```

*(If `gh` is unavailable locally, pass the Azure subscription ID explicitly from your approved Azure login via `az login` and `az account show`.)*
