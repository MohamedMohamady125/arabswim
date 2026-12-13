import api from './client'

// Catalogue-driven reports (deterministic, no AI) — backend reports/catalogue.py
export const getReportCatalogue = () => api.get('/reports/catalogue/')
export const runReport = (section, reportId, params) =>
  api.get(`/reports/run/${section}/${reportId}/`, { params })
