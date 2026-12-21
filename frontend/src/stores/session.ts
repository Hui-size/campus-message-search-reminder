import { defineStore } from "pinia";
export const useSession = defineStore("session", {
  state: () => ({ token: sessionStorage.getItem("token") || "", kb: "" }),
  actions: {
    setToken(value: string) {
      this.token = value;
      this.kb = "";
      sessionStorage.setItem("token", value);
    },
  },
});
