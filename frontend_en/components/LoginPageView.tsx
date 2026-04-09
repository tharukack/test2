"use client";

import { Box, Container, Paper, Stack, Text, Title } from "@mantine/core";

import { LoginForm } from "@/components/LoginForm";

export function LoginPageView() {
  return (
    <Box
      style={{
        minHeight: "100vh",
        position: "relative",
        overflow: "hidden",
        background:
          "radial-gradient(circle at 50% 0%, rgba(184, 236, 255, 0.55), transparent 34%), linear-gradient(180deg, #8ec8ef 0%, #d8eefb 44%, #f6fbff 100%)",
      }}
    >
      <Box
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(circle at 10% 88%, rgba(255,255,255,0.95), transparent 14%), radial-gradient(circle at 22% 93%, rgba(255,255,255,0.9), transparent 18%), radial-gradient(circle at 78% 90%, rgba(255,255,255,0.95), transparent 16%), radial-gradient(circle at 94% 96%, rgba(255,255,255,0.88), transparent 20%)",
          pointerEvents: "none",
        }}
      />
      <Box
        style={{
          position: "absolute",
          left: "50%",
          top: "56%",
          width: "82vw",
          height: "82vw",
          maxWidth: 940,
          maxHeight: 940,
          transform: "translate(-50%, -50%)",
          borderRadius: "50%",
          border: "1px solid rgba(255,255,255,0.45)",
          opacity: 0.72,
          pointerEvents: "none",
        }}
      />
      <Box
        style={{
          position: "absolute",
          left: "50%",
          top: "60%",
          width: "64vw",
          height: "64vw",
          maxWidth: 740,
          maxHeight: 740,
          transform: "translate(-50%, -50%)",
          borderRadius: "50%",
          border: "1px solid rgba(255,255,255,0.32)",
          opacity: 0.62,
          pointerEvents: "none",
        }}
      />

      <Container size="xl" py="xl" style={{ position: "relative", zIndex: 1, minHeight: "100vh" }}>
        <Text fw={800} mt={4} style={{ marginLeft: "24px" }}>
          Bugsy
        </Text>

        <Box
          style={{
            minHeight: "calc(100vh - 96px)",
            display: "grid",
            placeItems: "center",
          }}
        >
          <Paper
            radius={32}
            p={0}
            shadow="xl"
            style={{
              width: "100%",
              maxWidth: 430,
              background: "rgba(255,255,255,0.56)",
              backdropFilter: "blur(22px)",
              border: "1px solid rgba(255,255,255,0.68)",
              boxShadow: "0 40px 90px rgba(59, 93, 129, 0.18)",
            }}
          >
            <Stack gap="md" p={34}>
              <Box
                style={{
                  width: 54,
                  height: 54,
                  borderRadius: 18,
                  display: "grid",
                  placeItems: "center",
                  margin: "0 auto",
                  background: "rgba(255,255,255,0.82)",
                  boxShadow: "0 12px 30px rgba(74, 112, 150, 0.16)",
                }}
              >
                <Text fw={800} size="xl">
                  B
                </Text>
              </Box>

              <Stack gap={6} ta="center">
                <Title order={2}>Login</Title>
              </Stack>

              <LoginForm />
            </Stack>
          </Paper>
        </Box>
      </Container>
    </Box>
  );
}
