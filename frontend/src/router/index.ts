import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import MigrationWorkbench from '@/views/MigrationWorkbench.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/migration', name: 'migration', component: MigrationWorkbench, props: true },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
