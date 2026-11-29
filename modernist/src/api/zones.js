import api from './client'

const multipart = { headers: { 'Content-Type': 'multipart/form-data' } }

// Zones (regional bodies)
export const getZones = (params) => api.get('/zones/', { params })
export const getZone = (id) => api.get(`/zones/${id}/`)
export const getZoneProfile = (id) => api.get(`/zones/${id}/profile/`)
export const getZoneMedals = (id) => api.get(`/zones/${id}/medals/`)

// Club-parity report endpoints (aggregated across member clubs)
export const getZoneRecords = (id) => api.get(`/zones/${id}/records/`)
export const getZoneStats = (id) => api.get(`/zones/${id}/stats/`)
export const getZoneRanking = (id) => api.get(`/zones/${id}/ranking/`)
export const getZoneTimes = (id, params) => api.get(`/zones/${id}/times/`, { params })
export const getZoneProgression = (id, params) => api.get(`/zones/${id}/season-progression/`, { params })
export const getZoneDepth = (id, params) => api.get(`/zones/${id}/depth/`, { params })
export const getZonePrediction = (id, params) => api.get(`/zones/${id}/prediction/`, { params })
export const createZone = (data) => api.post('/zones/', data, multipart)
export const updateZone = (id, data) => api.patch(`/zones/${id}/`, data, multipart)
export const deleteZone = (id) => api.delete(`/zones/${id}/`)
export const uploadZoneLogo = (id, formData) => api.post(`/zones/${id}/upload_logo/`, formData, multipart)
export const uploadZoneBanner = (id, formData) => api.post(`/zones/${id}/upload_banner/`, formData, multipart)

// Zone board members
export const getZoneBoard = (params) => api.get('/zone-board-members/', { params })
export const createZoneBoardMember = (data) => api.post('/zone-board-members/', data, multipart)
export const updateZoneBoardMember = (id, data) => api.patch(`/zone-board-members/${id}/`, data, multipart)
export const deleteZoneBoardMember = (id) => api.delete(`/zone-board-members/${id}/`)
