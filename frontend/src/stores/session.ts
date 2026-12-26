import { defineStore } from "pinia";
export const useSession = defineStore("session", {
  state: () => ({
    token: sessionStorage.getItem("token") || "",
    kb: "",
    cloudAllowed: false,
  }),
  actions: {
    setToken(value: string) {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith("message-dates:")) sessionStorage.removeItem(key);
      }
      this.cloudAllowed = false;
      this.token = value;
      this.kb = "";
      sessionStorage.setItem("token", value);
    },
  },
});
