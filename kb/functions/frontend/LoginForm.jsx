// name: LoginForm
// layer: frontend
// purpose: Controlled email/password sign-in form that calls an onSubmit handler.
import { useState } from "react";
export function LoginForm({ onSubmit }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const disabled = !email || !password;
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit({ email, password }); }}>
      <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" />
      <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
      <button disabled={disabled}>Sign in</button>
    </form>
  );
}
