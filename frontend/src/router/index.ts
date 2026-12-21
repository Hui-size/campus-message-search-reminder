import { createRouter, createWebHashHistory } from "vue-router";
import { useSession } from "../stores/session";
import Login from "../views/Login.vue";
import Workspace from "../views/Workspace.vue";
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/login", component: Login },
    { path: "/", component: Workspace },
  ],
});
router.beforeEach((to) =>
  !useSession().token && to.path != "/login" ? "/login" : true,
);
export default router;
