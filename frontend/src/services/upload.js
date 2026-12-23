import api from './api';

export const MAX_FILE_SIZE_MB = import.meta.env.VITE_DEMO_MODE === 'true' ? 2 : 20;

export function pdfProblem(file) {
  if (!file || file.type !== 'application/pdf') return 'Please select a valid PDF file.';
  if (file.size > MAX_FILE_SIZE_MB * 1024 * 1024) return `The file is larger than ${MAX_FILE_SIZE_MB} MB.`;
  return '';
}

export async function uploadPdf(file) {
  const formData = new FormData();
  formData.append('file', file);
  const response = await api.post('/documents/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' }
  });
  return response.data;
}
