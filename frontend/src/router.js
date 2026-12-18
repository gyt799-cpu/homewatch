import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/login', name: 'login', component: () => import('./views/Login.vue'), meta: { public: true } },
  { path: '/', name: 'dashboard', component: () => import('./views/Dashboard.vue') },
  { path: '/cameras', name: 'cameras', component: () => import('./views/MonitorWall.vue') },
  { path: '/home', name: 'home', component: () => import('./views/SmartHome.vue') },
  { path: '/device/:id', name: 'device', component: () => import('./views/DeviceDetail.vue'), props: true },
  { path: '/devices', name: 'devices', component: () => import('./views/Devices.vue'), meta: { adminOnly: true } },
  { path: '/alerts', name: 'alerts', component: () => import('./views/Alerts.vue'), meta: { adminOnly: true } },
  { path: '/settings', name: 'settings', component: () => import('./views/Settings.vue') },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

export default createRouter({ history: createWebHistory(), routes })
