import { forward } from "@/lib/forward";

const handle = (request: Request) => forward(request, "/webhooks/whatsapp", 20_000);

export { handle as GET, handle as POST };
