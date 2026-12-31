param name string
param location string = resourceGroup().location
param maxGpu int = 6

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
