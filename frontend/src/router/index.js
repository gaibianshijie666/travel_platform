import { createRouter, createWebHashHistory } from 'vue-router'
import { state, can } from '../api/client.js'
import Layout from '../views/Layout.vue'
import Login from '../views/Login.vue'

export const pages = [
  {
    path: 'chat/:sid?',
    name: 'chat',
    title: '旅行助理',
    icon: 'chat',
    component: () => import('../views/Chat.vue'),
  },
  {
    path: 'trips',
    name: 'trips',
    title: '行程规划',
    icon: 'map',
    component: () => import('../views/Trips.vue'),
  },
  {
    path: 'graph',
    name: 'graph',
    title: '地点图谱',
    icon: 'connect',
    component: () => import('../views/Graph.vue'),
  },
  {
    path: 'hotels',
    name: 'hotels',
    title: '找酒店',
    icon: 'hotel',
    component: () => import('../views/Hotels.vue'),
  },
  {
    path: 'inventory',
    name: 'inventory',
    title: '酒店管理',
    icon: 'controls',
    permission: 'inventory:manage',
    component: () => import('../views/Inventory.vue'),
  },
  {
    path: 'orders',
    name: 'orders',
    title: '我的订单',
    icon: 'orders',
    component: () => import('../views/Orders.vue'),
  },
  {
    path: 'profile',
    name: 'profile',
    title: '个人中心',
    icon: 'user',
    permission: 'orders:own',
    component: () => import('../views/Profile.vue'),
  },
  {
    path: 'merchant',
    name: 'merchant',
    title: '商家中心',
    icon: 'bag',
    permission: 'orders:own',
    component: () => import('../views/Merchant.vue'),
  },
  {
    path: 'marketing',
    name: 'marketing',
    title: '评价与优惠券',
    icon: 'star',
    permission: 'orders:manage',
    component: () => import('../views/Marketing.vue'),
  },
  {
    path: 'merchant-review',
    name: 'merchant-review',
    title: '商家审核',
    icon: 'doc',
    permission: 'merchants:review',
    component: () => import('../views/MerchantReview.vue'),
  },
  {
    path: 'system',
    name: 'system',
    title: '系统管理',
    icon: 'settings',
    permission: 'system:manage',
    component: () => import('../views/System.vue'),
  },
  {
    path: 'stats',
    name: 'stats',
    title: '经营看板',
    icon: 'trend',
    permission: 'reports:read',
    component: () => import('../views/Dashboard.vue'),
  },
  {
    path: 'knowledge',
    name: 'knowledge',
    title: '知识库',
    icon: 'knowledge',
    permission: 'documents:write',
    component: () => import('../views/Knowledge.vue'),
  },
  {
    path: 'users',
    name: 'users',
    title: '账号权限',
    icon: 'user',
    permission: 'users:manage',
    component: () => import('../views/Users.vue'),
  },
  {
    path: 'audit',
    name: 'audit',
    title: '操作审计',
    icon: 'audit',
    permission: 'audit:read',
    component: () => import('../views/Audit.vue'),
  },
]
export const titleOf = (p) => (p?.name === 'orders' && can('orders:manage') ? '订单管理' : p?.title)
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/login', name: 'login', component: Login },
    {
      path: '/',
      component: Layout,
      children: pages.map((p) => ({ path: p.path, name: p.name, component: p.component, meta: { page: p } })),
    },
    { path: '/:pathMatch(.*)*', redirect: '/chat' },
  ],
})
router.beforeEach((to) => {
  if (!state.user && to.name !== 'login') return '/login'
  if (
    state.user &&
    (!to.name || to.name === 'login' || (to.meta.page?.permission && !can(to.meta.page.permission)))
  )
    return '/chat'
})
router.afterEach((to) => {
  document.title = (titleOf(to.meta.page) || '登录') + ' · 行屿旅行'
})
export default router
