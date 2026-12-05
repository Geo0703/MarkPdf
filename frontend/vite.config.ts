import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { VitePWA } from 'vite-plugin-pwa';

/**
 * Configuração do Vite com suporte a GitHub Pages e PWA instalável.
 * O plugin VitePWA gera automaticamente o manifest.webmanifest e o Service Worker
 * para que o MarkPDF possa ser instalado no celular e no desktop.
 */
export default defineConfig({
  base: '/MarkPdf/',
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['icon.svg'],
      manifest: {
        name: 'MarkPDF — Editor de PDF em Markdown',
        short_name: 'MarkPDF',
        description: 'Edite PDFs em Markdown com preview em tempo real e histórico local.',
        theme_color: '#2563eb',
        background_color: '#f1f5f9',
        display: 'standalone',
        lang: 'pt-BR',
        icons: [
          {
            src: 'icon.svg',
            sizes: 'any',
            type: 'image/svg+xml',
            purpose: 'any maskable',
          },
        ],
      },
    }),
  ],
  server: {
    port: 5173,
  },
});
