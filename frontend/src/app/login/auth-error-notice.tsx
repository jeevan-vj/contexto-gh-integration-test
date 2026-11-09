export function AuthErrorNotice({ message }: { message: string }) {
  if (!message) {
    return null;
  }
  return <p className="mt-3 text-sm text-red-600">{message}</p>;
}
