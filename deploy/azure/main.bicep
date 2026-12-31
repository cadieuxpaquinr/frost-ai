param name string
param location string = resourceGroup().location
param maxGpu int = 6

@description('Microsoft Entra security group for AKS administrators')
@minLength(36)
@maxLength(36)
param adminGroup string

@description('Canonical administrator public egress CIDR ranges')
@minLength(1)
param apiRanges array

param workspaceId string

resource cluster 'Microsoft.ContainerService/managedClusters@2025-04-01' = {
  name: name
  location: location
  identity: { type: 'SystemAssigned' }
  sku: {
    name: 'Base'
    tier: 'Free'
  }
  properties: {
    dnsPrefix: name
    enableRBAC: true
    disableLocalAccounts: true
    aadProfile: {
      managed: true
      adminGroupObjectIDs: [adminGroup]
    }
    apiServerAccessProfile: {
      authorizedIPRanges: apiRanges
    }
    autoUpgradeProfile: {
      upgradeChannel: 'patch'
      nodeOSUpgradeChannel: 'NodeImage'
    }
    oidcIssuerProfile: { enabled: true }
    securityProfile: {
      workloadIdentity: { enabled: true }
    }
    workloadAutoScalerProfile: {
      keda: { enabled: true }
    }
    networkProfile: {
      networkPlugin: 'azure'
      networkPluginMode: 'overlay'
      networkPolicy: 'azure'
      loadBalancerSku: 'standard'
    }
    agentPoolProfiles: [
      {
        name: 'system'
        mode: 'System'
        count: 2
        vmSize: 'Standard_D8as_v5'
        osDiskSizeGB: 64
        osDiskType: 'Managed'
        type: 'VirtualMachineScaleSets'
      }
      {
        name: 'gpu'
        mode: 'User'
        count: 2
        enableAutoScaling: true
        minCount: 2
        maxCount: maxGpu
        vmSize: 'Standard_NC4as_T4_v3'
        osDiskSizeGB: 64
        osDiskType: 'Managed'
        nodeTaints: ['nvidia.com/gpu=present:NoSchedule']
        type: 'VirtualMachineScaleSets'
      }
    ]
  }
}
output kubelet string = cluster.properties.identityProfile.kubeletidentity.objectId

resource audit 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'frost-security'
  scope: cluster
  properties: {
    workspaceId: workspaceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      {
        category: 'kube-audit-admin'
        enabled: true
      }
      {
        category: 'guard'
        enabled: true
      }
    ]
  }
}
