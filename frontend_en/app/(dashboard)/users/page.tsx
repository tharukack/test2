import { UsersView } from "@/components/UsersView";
import { getUsers } from "@/lib/dashboard";

export const dynamic = "force-dynamic";

export default async function UsersPage() {
  const users = await getUsers();

  return <UsersView users={users} />;
}
