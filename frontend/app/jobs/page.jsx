import OutpostHRPage from "../outposthr-page";

function firstParam(value) {
  return Array.isArray(value) ? value[0] || "" : value || "";
}

export default async function JobsPage({ searchParams }) {
  const params = await searchParams;
  const initialJobId = firstParam(params?.job);
  const initialCandidateId = firstParam(params?.candidate);

  return (
    <OutpostHRPage
      initialView="jobs"
      initialJobId={initialJobId}
      initialCandidateId={initialCandidateId}
    />
  );
}
