targetScope = 'resourceGroup'

@description('Existing network-integrated Container Apps environment with private connectivity to the coordination database.')
param environmentId string
@description('Existing identity with scoped image pull and secret read privileges.')
param identityId string
param location string = resourceGroup().location
param registryName string
@minLength(64)
@maxLength(64)
param imageSha256 string
@description('Versioned Key Vault URL containing only the report_control role DSN with verify-full.')
param controlSecretUrl string
param tenantId string = tenant().tenantId
param browserId string
param audienceId string

var registry = '${registryName}.azurecr.io'
resource service 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'dataforge-reports'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identityId}': {}
    }
  }
  properties: {
    managedEnvironmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        allowInsecure: false
        targetPort: 8000
        transport: 'auto'
      }
      registries: [
        { server: registry, identity: identityId }
      ]
      secrets: [
        { name: 'control-dsn', keyVaultUrl: controlSecretUrl, identity: identityId }
      ]
    }
    template: {
      containers: [
        {
          name: 'reports'
          image: '${registry}/dataforge-reports@sha256:${imageSha256}'
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'REPORT_TENANT', value: tenantId }
            { name: 'REPORT_BROWSER', value: browserId }
            { name: 'REPORT_AUDIENCE', value: audienceId }
            { name: 'REPORT_CONTROL_DSN', secretRef: 'control-dsn' }
          ]
          probes: [
            {
              type: 'Liveness'
              httpGet: { path: '/healthz', port: 8000 }
              periodSeconds: 20
              initialDelaySeconds: 10
            }
            {
              type: 'Readiness'
              httpGet: { path: '/readyz', port: 8000 }
              periodSeconds: 15
            }
          ]
        }
      ]
      scale: { minReplicas: 0, maxReplicas: 2 }
    }
  }
}
output origin string = 'https://${service.properties.configuration.ingress.fqdn}'
