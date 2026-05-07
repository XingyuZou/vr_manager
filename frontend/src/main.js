import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import Home from './views/Home.vue'
import Folder from './views/Folder.vue'
import ActorList from './views/ActorList.vue'
import Settings from './views/Settings.vue'
import Tasks from './views/Tasks.vue'

const routes = [
  { path: '/', component: Home },
  { path: '/folder/:id', component: Folder, props: true },
  { path: '/actors', component: ActorList },
  { path: '/tasks', component: Tasks },
  { path: '/settings', component: Settings },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

createApp(App).use(router).mount('#app')
