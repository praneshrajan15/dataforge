# Deployment

Deploy DataForge services only in the existing Azure account and subscription
configured by `PLAYGROUND_AZURE_SUBSCRIPTION_ID` in the repository's GitHub
Actions settings. Use this policy for previews, production, and recovery.
Keep recovery in Azure by rolling back to the last verified revision.

The public docs, Playground, and Playground API share the `dataforge-playground`
Azure Container App in `rg-dataforge-playground`, East US 2. Its images come
from `dataforgeplayground04870c41.azurecr.io/playground`.

- [Documentation](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/docs/)
- [Playground](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/playground/)
- [API health and deployed commit](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/api/health)

GitHub Actions builds and qualifies the image. Use the verified registry
digest to roll out the revision, then check the public docs, Playground, and
API against that commit. Cloudflare Pages, Cloudflare Workers, and Hugging
Face Spaces are historical hosting targets. Package and model registries
still distribute artifacts. [Azure deployment runbook](https://github.com/praneshrajan15/dataforge/blob/main/playground/web/DEPLOY.md)
