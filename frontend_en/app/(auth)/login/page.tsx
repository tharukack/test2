import { redirect } from "next/navigation";

import { LoginPageView } from "@/components/LoginPageView";
import { getAuthenticatedUser } from "@/lib/auth";

export default async function LoginPage() {
  const user = await getAuthenticatedUser();
  if (user) {
    redirect("/");
  }

  return <LoginPageView />;
}
