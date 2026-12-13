targetScope = 'resourceGroup'

@description('Use a new reporting resource group in the approved subscription.')
param location string = resourceGroup().location
@description('Approved non-overlapping private /23 for report coordination.')
param networkCidr string

var name = 'dataforge-reports'
var appSubnet = 'apps'
var dbSubnet = 'postgres'
resource network 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: '${name}-vnet'
  location: location
  properties: {
    addressSpace: { addressPrefixes: [networkCidr] }
    subnets: [
      {
        name: appSubnet
        properties: {
          addressPrefix: cidrSubnet(networkCidr, 24, 0)
          delegations: [
            {
              name: 'workload-profiles'
              properties: { serviceName: 'Microsoft.App/environments' }
            }
          ]
        }
      }
      {
        name: dbSubnet
        properties: {
          addressPrefix: cidrSubnet(networkCidr, 24, 1)
          delegations: [
            {
              name: 'flexible-server'
              properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' }
            }
          ]
        }
      }
    ]
  }
}

resource zone 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: 'coord-${uniqueString(resourceGroup().id)}.postgres.database.azure.com'
  location: 'global'
}
resource link 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: zone
  name: 'reports'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: network.id }
  }
}
resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${name}-env'
  location: location
  properties: {
    workloadProfiles: [
      { name: 'Consumption', workloadProfileType: 'Consumption' }
    ]
    vnetConfiguration: {
      infrastructureSubnetId: '${network.id}/subnets/${appSubnet}'
      internal: false
    }
    appLogsConfiguration: { destination: 'azure-monitor' }
  }
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${name}-service'
  location: location
}
output environmentId string = environment.id
output identityId string = identity.id
output subnetId string = '${network.id}/subnets/${dbSubnet}'
output dnsZoneId string = zone.id
