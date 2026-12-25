<script setup lang="ts">
const paths = {
  panelClose:
    "M4 3.5h16a1.5 1.5 0 0 1 1.5 1.5v14a1.5 1.5 0 0 1-1.5 1.5H4A1.5 1.5 0 0 1 2.5 19V5A1.5 1.5 0 0 1 4 3.5ZM15 4v16M8 9l3 3-3 3",
  panelOpen:
    "M4 3.5h16a1.5 1.5 0 0 1 1.5 1.5v14a1.5 1.5 0 0 1-1.5 1.5H4A1.5 1.5 0 0 1 2.5 19V5A1.5 1.5 0 0 1 4 3.5ZM15 4v16M10 9l-3 3 3 3",
  logout: "M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5M10 12h11m-4-4 4 4-4 4",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  shield: "M12 2 3 6v5q0 7 9 11 9-4 9-11V6zM8 12l3 3 5-6",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  expand: "M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6",
  shrink: "M9 3v6H3m12-6v6h6M3 15h6v6m6 0v-6h6",
  list: "M8 6h13M8 12h13M8 18h13M3 6h1m-1 6h1m-1 6h1",
  history: "M3 11a9 9 0 1 1 2 7M3 4v7h7M12 7v5l3 2",
  send: "M12 20V4M5 11l7-7 7 7",
  arrow: "M6 18 18 6M7 6h11v11",
  person: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21a8 6 0 0 1 16 0",
  logo: "M12 2 21 7v10l-9 5-9-5V7z M3 7l9 5 9-5 M12 12v10",
  file: "M5 2h9l5 5v15H5zM14 2v6h5M8 12h8m-8 4h6",
  pdf: "M5 2h9l5 5v15H5zM14 2v6h5M8 17q5-8 4-6t4 5q-7-1-8 1Z",
  markdown: "M5 2h9l5 5v15H5zM14 2v6h5M8 17v-5l4 4 4-4v5",
  trash: "M3 6h18M9 6V3h6v3m-9 0 1 15h10l1-15M10 10v7m4-7v7",
  copy: "M9 9h12v12H9zM5 15H3V3h12v2",
  upload: "M12 15V3M7 8l5-5 5 5M3 15v5h18v-5",
  back: "M20 12H4m7-7-7 7 7 7",
  people:
    "M15 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM3 20a8 6 0 0 1 16 0M18 5q5 3 0 6M20 15q3 1 3 5",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM15 15l6 6",
  mail: "M5 4h14a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3ZM3 6l9 7 9-7",
  tasks: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM7.5 12l3 3 6-7",
  folder: "M2 5h8l2 3h10v12H2z",
  chat: "M7 18H6a4 4 0 0 1-4-4V7a4 4 0 0 1 4-4h12a4 4 0 0 1 4 4v7a4 4 0 0 1-4 4h-6l-5 4z",
  report:
    "M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2ZM9 8h6m-6 5h5",
  down: "m6 9 6 6 6-6",
  plus: "M12 4v16M4 12h16",
  more: "M4 12h.1M12 12h.1M20 12h.1",
  check: "m5 12 4 4L19 6",
  close: "M6 6l12 12M18 6 6 18",
  sort: "M8 20V4L4 8m12-4v16l4-4",
  filter: "M3 5h18M6 12h12m-9 7h6",
  settings:
    "M3 7h6m4 0h8M3 17h10m4 0h4M13 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm4 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z",
  refresh: "M20 10a8 8 0 1 0-1 7M20 4v6h-6",
  menu: "M4 5h16M4 12h16M4 19h16",
  bell: "M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 21h4",
  edit: "M4 16 16 4a3 3 0 0 1 4 4L8 20l-5 1zM14 6l4 4",
};
withDefaults(defineProps<{ name: keyof typeof paths; size?: number }>(), {
  size: 18,
});
</script>
<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="name === 'more' ? 3 : 1.7"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="paths[name]" />
  </svg>
</template>
