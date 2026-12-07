import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import App from './App'
import './styles/index.css'
import './styles/App.css'
import './styles/platform.css'
import './styles/backend-library.css'
import './styles/landing.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfigProvider
      locale={zhCN}
      button={{ autoInsertSpace: false }}
      theme={{
        token: {
          colorPrimary: '#315fc4',
          colorText: '#35455f',
          colorTextSecondary: '#52637b',
          colorTextPlaceholder: '#69768a',
          colorTextDisabled: '#909aad',
          colorBorder: '#d8dfeb',
          colorBgContainer: 'rgba(255,255,255,0.94)',
          colorBgElevated: '#ffffff',
          fontFamily: 'Inter, "Segoe UI", "Microsoft YaHei", sans-serif',
          fontSize: 13,
          borderRadius: 10,
          controlHeight: 32,
          boxShadow: '0 4px 16px rgba(30,48,80,.06)',
        },
        components: {
          Button: {
            defaultShadow: 'none',
            primaryShadow: 'none',
          },
          Select: { optionSelectedBg: '#edf2ff' },
        },
      }}
    >
      <AntApp>
        <App />
      </AntApp>
    </ConfigProvider>
  </StrictMode>,
)
