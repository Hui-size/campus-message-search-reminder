import { defineStore } from "pinia";
export const useSession = defineStore("session", {
  state: () => ({
    token: sessionStorage.getItem("token") || "",
    kb: "",
    cloudAllowed: false,
  }),
  actions: {
    setToken(value: string) {
      this.cloudAllowed = false;
      this.token = value;
      this.kb = "";
      sessionStorage.setItem("token", value);
    },
  },
});
