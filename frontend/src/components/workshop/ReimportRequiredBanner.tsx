export default function ReimportRequiredBanner() {
  return (
    <div role="alert" className="rounded-lg p-4 text-sm" style={{ backgroundColor: 'rgba(245,158,11,0.1)', border: '1px solid rgba(245,158,11,0.4)' }}>
      <p className="mb-1 font-medium" style={{ color: '#fcd34d' }}>Reimport required</p>
      <p>
        This project was analysed before the Workshop existed, so the server has no stored source copy for it.
        Use “Import a repository” above to upload the repository as a new project.
      </p>
    </div>
  )
}
