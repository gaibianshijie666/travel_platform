import { createApp, defineAsyncComponent } from 'vue'
import ElButton from 'element-plus/es/components/button/index.mjs'
import ElInput from 'element-plus/es/components/input/index.mjs'
import ElDialog from 'element-plus/es/components/dialog/index.mjs'
import ElDrawer from 'element-plus/es/components/drawer/index.mjs'
import ElCheckbox from 'element-plus/es/components/checkbox/index.mjs'
import ElSwitch from 'element-plus/es/components/switch/index.mjs'
import ElPopover from 'element-plus/es/components/popover/index.mjs'
import ElTooltip from 'element-plus/es/components/tooltip/index.mjs'
import ElLoading from 'element-plus/es/components/loading/index.mjs'
import ElConfigProvider from 'element-plus/es/components/config-provider/index.mjs'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/date-picker/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/checkbox/style/css'
import 'element-plus/es/components/switch/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/popover/style/css'
import 'element-plus/es/components/tooltip/style/css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import './styles/theme.css'
import router from './router/index.js'
import App from './App.vue'
import Icon from './components/Icon.vue'
import { initialize } from './api/client.js'

const app = createApp(App)
for (const c of [
  ElButton,
  ElInput,
  ElDialog,
  ElDrawer,
  ElCheckbox,
  ElSwitch,
  ElPopover,
  ElTooltip,
  ElConfigProvider,
])
  app.use(c)
app.component(
  'ElDatePicker',
  defineAsyncComponent(() => import('element-plus/es/components/date-picker/index.mjs')),
)
app.component(
  'ElPagination',
  defineAsyncComponent(() => import('element-plus/es/components/pagination/index.mjs')),
)
app.component(
  'ElSelect',
  defineAsyncComponent(() => import('element-plus/es/components/select/index.mjs')),
)
app.component(
  'ElOption',
  defineAsyncComponent(() => import('element-plus/es/components/select/index.mjs').then((m) => m.ElOption)),
)
app.use(ElLoading)
app.component('Icon', Icon)
initialize().finally(() => {
  app.use(router)
  app.mount('#app')
})
