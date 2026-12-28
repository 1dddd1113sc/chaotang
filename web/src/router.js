import { createRouter, createWebHistory, createWebHashHistory } from 'vue-router'
import { useTaskStore } from './stores.js'
import PalaceView from './views/PalaceView.vue'
import CourtView from './views/CourtView.vue'
import RosterView from './views/RosterView.vue'
import StageView from './views/StageView.vue'
import YangxinView from './views/YangxinView.vue'
import HaremView from './views/HaremView.vue'
import ChuxiuView from './views/ChuxiuView.vue'
import CityView from './views/CityView.vue'
import ZichenView from './views/ZichenView.vue'
import TaiyiView from './views/TaiyiView.vue'
import ZongrenView from './views/ZongrenView.vue'
import YamenView from './views/YamenView.vue'
import XuanzhengView from './views/XuanzhengView.vue'
import MapView from './views/MapView.vue'
import NewGameView from './views/NewGameView.vue'
import StudyView from './views/StudyView.vue'
import CityPeopleView from './views/CityPeopleView.vue'
import WulinView from './views/WulinView.vue'
import RumorView from './views/RumorView.vue'
import OutSceneView from './views/OutSceneView.vue'

// 桌面壳（Steam）用 file:// 载入 dist —— 此时 history 模式不工作，必须走 hash
const inShell = typeof location !== 'undefined' && location.protocol === 'file:'

const router = createRouter({
  history: inShell ? createWebHashHistory() : createWebHistory(),
  routes: [
    { path: '/', component: () => import('./views/StartView.vue'), meta: { entry: true, title: '开始' } },
    { path: '/load', component: () => import('./views/LoadGameView.vue'), meta: { entry: true, title: '载入存档' } },
    { path: '/enter', component: () => import('./views/EnterView.vue'), meta: { entry: true, title: '御驾入宫' } },
    { path: '/palace', component: PalaceView, meta: { title: '紫禁城' } },        // 紫禁城主界面（场合枢纽）
    { path: '/court', component: CourtView, meta: { title: '朝堂' } },          // 朝堂：五阁臣群奏 + 十部门
    { path: '/yangxin', component: YangxinView, meta: { title: '养心殿' } },      // 养心殿：召对场合
    { path: '/harem', component: HaremView, meta: { title: '后宫' } },          // 后宫：妃嫔场合
    { path: '/chuxiu', component: ChuxiuView, meta: { title: '储秀殿' } },
    { path: '/city', component: CityView, meta: { title: '京城' } },            // 京城：市集微服场合
    { path: '/zichen', component: ZichenView, meta: { title: '紫宸殿' } },        // 紫宸殿：存档管理（原版紫宸殿口径）
    { path: '/taiyi', component: TaiyiView, meta: { title: '太医院' } },          // 太医院：出诊/治病/丹药
    { path: '/zongren', component: ZongrenView, meta: { title: '宗人府' } },      // 宗人府：皇嗣/立储/继位
    { path: '/yamen', component: YamenView, meta: { title: '衙门' } },          // 衙门：查案/大牢/御史出差
    { path: '/xuanzheng', component: XuanzhengView, meta: { title: '外交' } },  // 宣政殿：外交/联姻/联盟
    { path: '/map', component: MapView, meta: { title: '山河图' } },              // 大地图：势力分布/军团/出征
    { path: '/newgame', component: NewGameView, meta: { entry: true, title: '开创新朝' } },      // 开国建号：国号年号/难度/落档
    { path: '/roster', component: RosterView, meta: { title: '花名册' } },        // 名册（查人工具）
    { path: '/study', component: StudyView, meta: { title: '西殿用功' } },          // 西殿用功：藏书阁/习武场/琴音楼
    { path: '/city/people', component: CityPeopleView, meta: { title: '市井' } }, // 京城市井人物（jingCheng_RoleMap）
    { path: '/wulin', component: WulinView, meta: { title: '武林' } },          // 江湖武林榜（wuLinLv/ruChaoLv）
    { path: '/rumor', component: RumorView, meta: { title: '风闻' } },          // 江湖风闻（jiangHuChuanWen）
    // 路人场合（原版 luren palace 层）：进路由即 sceneEnter，个体条自动浮现
    { path: '/palace-notes', component: OutSceneView, props: { sceneKey: 'notes' }, meta: { title: '内廷见闻' } },
    { path: '/baique', component: OutSceneView, props: { sceneKey: 'baique' }, meta: { title: '无时之阙 · 白' } },
    { path: '/heique', component: OutSceneView, props: { sceneKey: 'heique' }, meta: { title: '无时之阙 · 黑' } },
    { path: '/garden', component: OutSceneView, props: { sceneKey: 'garden' }, meta: { title: '御花园' } },
    { path: '/suburb', component: OutSceneView, props: { sceneKey: 'suburb' }, meta: { title: '郊外' } },
    { path: '/hunting', component: OutSceneView, props: { sceneKey: 'hunting' }, meta: { title: '狩猎场' } },
    { path: '/fishing', component: OutSceneView, props: { sceneKey: 'fishing' }, meta: { title: '河畔钓鱼' } },
    { path: '/dongshi', component: OutSceneView, props: { sceneKey: 'dongshi' }, meta: { title: '东市' } },
    { path: '/xishi', component: OutSceneView, props: { sceneKey: 'xishi' }, meta: { title: '西市' } },
    { path: '/yipinlou', component: OutSceneView, props: { sceneKey: 'yipinlou' }, meta: { title: '一品楼' } },
    { path: '/yunhudu', component: OutSceneView, props: { sceneKey: 'yunhudu' }, meta: { title: '云湖渡' } },
    { path: '/honglu', component: OutSceneView, props: { sceneKey: 'honglu' }, meta: { title: '鸿胪寺' } },
    { path: '/yiguan', component: OutSceneView, props: { sceneKey: 'yiguan' }, meta: { title: '驿馆' } },
    { path: '/yuxiaoji', component: OutSceneView, props: { sceneKey: 'yuxiaoji' }, meta: { title: '玉销记' } },
    // 角色即路由：/chat/name:潘君兰 / /chat/role:32 / /chat/chancellor
    { path: '/chat/:roleRef', component: StageView, meta: { title: '御前召对' } },
    { path: '/:pathMatch(.*)*', redirect: '/' }   // 通用召对场合
  ]
})

// 全局互斥：任何写档任务（奏对/朱批/结算/场合事务）未毕，不许切场景另起任务。
// Vue Router 先跑组件离场闸，再跑此全局闸；组件不得在检查前释放正在进行的任务。
router.beforeEach((to, from) => {
  if (to.path === from.path) return true
  const task = useTaskStore()
  if (!task.busy) return true
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('yzg2:task-blocked', { detail: task.hint }))
  }
  return false
})

export default router
