import { createTheme } from "@mantine/core";

export const theme = createTheme({
  fontFamily: "var(--font-body), sans-serif",
  headings: {
    fontFamily: "var(--font-heading), sans-serif",
  },
  primaryColor: "brand",
  defaultRadius: "md",
  white: "#fbfdff",
  black: "#0f1728",
  colors: {
    brand: [
      "#eef7ff",
      "#d9ebff",
      "#b3d5ff",
      "#85bcff",
      "#5da6ff",
      "#4197ff",
      "#2c8dff",
      "#1777e3",
      "#0c6acb",
      "#005cb3",
    ],
    ink: [
      "#eef1f8",
      "#dce0ea",
      "#b7c0d3",
      "#8e9cb9",
      "#6d7e9f",
      "#596d8e",
      "#4d627f",
      "#40536c",
      "#36485f",
      "#29394d",
    ],
    mint: [
      "#e9fff8",
      "#d2fff0",
      "#a1ffe1",
      "#6dfcd0",
      "#44f7c1",
      "#2bf4b8",
      "#1af3b2",
      "#08d89b",
      "#00c18a",
      "#00a777",
    ],
  },
  components: {
    Card: {
      defaultProps: {
        radius: "xl",
        withBorder: true,
      },
    },
    Paper: {
      defaultProps: {
        radius: "xl",
        withBorder: true,
      },
    },
    Button: {
      defaultProps: {
        radius: "xl",
      },
    },
  },
});
