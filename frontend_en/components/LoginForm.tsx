"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { Alert, Button, PasswordInput, Stack, TextInput } from "@mantine/core";

export function LoginForm() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError("");

    const response = await fetch("/api/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ username, password }),
    });

    setPending(false);

    if (!response.ok) {
      const payload = (await response.json().catch(() => null)) as { error?: string } | null;
      setError(payload?.error ?? "Login failed");
      return;
    }

    router.push("/");
    router.refresh();
  }

  return (
    <form onSubmit={handleSubmit}>
      <Stack gap="sm">
        <TextInput
          label="Username"
          placeholder="Enter username"
          value={username}
          onChange={(event) => setUsername(event.currentTarget.value)}
          autoComplete="username"
          required
          styles={{
            input: {
              height: 48,
              background: "rgba(244, 247, 252, 0.9)",
              borderColor: "rgba(183, 192, 211, 0.75)",
            },
          }}
        />
        <PasswordInput
          label="Password"
          placeholder="Enter password"
          value={password}
          onChange={(event) => setPassword(event.currentTarget.value)}
          autoComplete="current-password"
          required
          styles={{
            input: {
              height: 48,
              background: "rgba(244, 247, 252, 0.9)",
              borderColor: "rgba(183, 192, 211, 0.75)",
            },
          }}
        />
        {error ? <Alert color="red">{error}</Alert> : null}

        <Button
          type="submit"
          loading={pending}
          size="md"
          radius="xl"
          styles={{
            root: {
              background: "linear-gradient(180deg, #222733 0%, #11161f 100%)",
              boxShadow: "0 18px 28px rgba(17, 22, 31, 0.22)",
            },
          }}
        >
          Login
        </Button>
      </Stack>
    </form>
  );
}
