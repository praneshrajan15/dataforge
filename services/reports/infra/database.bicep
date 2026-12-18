targetScope = 'resourceGroup'

@description('Dedicated subnet delegated to Microsoft.DBforPostgreSQL/flexibleServers.')
param subnetId string
@description('Private DNS zone linked to the service and database networks.')
param dnsZoneId string
param location string = resourceGroup().location
param serverName string
param administratorLogin string
@secure()
param administratorLoginPassword string

resource server 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: serverName
  location: location
  sku: {
    name: 'Standard_B2s'
    tier: 'Burstable'
  }
  properties: {
    version: '16'
    createMode: 'Default'
    administratorLogin: administratorLogin
    administratorLoginPassword: administratorLoginPassword
    authConfig: {
      activeDirectoryAuth: 'Enabled'
      passwordAuth: 'Enabled'
      tenantId: tenant().tenantId
    }
    network: {
      delegatedSubnetResourceId: subnetId
      privateDnsZoneArmResourceId: dnsZoneId
      publicNetworkAccess: 'Disabled'
    }
    storage: {
      storageSizeGB: 32
    }
    backup: {
      backupRetentionDays: 14
      geoRedundantBackup: 'Disabled'
    }
  }
}
resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: server
  name: 'coordination'
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}
output endpoint string = server.properties.fullyQualifiedDomainName
