import { notFound } from 'next/navigation';
import CareFlowApp from '../../components/CareFlowApp.jsx';
import { isWorkspacePath } from '../../lib/routes.js';

// Every workspace section has its own address (/messages, /patients/<id>, ...).
// They all render the same app; it reads the section from the address bar.
// "/" is still served by app/page.jsx, and /auth/* and /billing/* keep their own
// pages because more specific routes win over this catch-all.
export default async function WorkspacePage({ params }) {
  const { slug } = await params;
  if (!isWorkspacePath(slug)) notFound();
  return <CareFlowApp />;
}
