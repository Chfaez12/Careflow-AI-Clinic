"""Remove every current platform owner (super admin) so a new one can be bootstrapped.

    uv run python scripts/remove_platform_owners.py            # show the plan, change nothing
    uv run python scripts/remove_platform_owners.py --confirm  # do it

For each current platform owner:

* No clinic connection (no membership, staff profile or patient-import job):
  the account is DELETED PERMANENTLY from Supabase Auth and CareFlow. This cannot
  be undone. Audit history keeps the event, with the actor shown as removed.
* Connected to a clinic (for example a clinic owner): the account is KEPT and only
  loses platform-owner access. Deleting it would also delete its clinic membership
  and staff profile, which appointments, visits and notes point to.

Afterwards no platform owner exists, so POST /auth/bootstrap-super-admin works
again for the new owner. Every step is written to the platform audit log.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
import app.models  # noqa: E402,F401  (registers every model)
from app.models.clinic import Clinic  # noqa: E402
from app.models.clinic_membership import ClinicMembership  # noqa: E402
from app.models.patient_import_job import PatientImportJob  # noqa: E402
from app.models.staff_member import StaffMember  # noqa: E402
from app.models.user import UserProfile  # noqa: E402
from app.services.auth_service import _admin_client  # noqa: E402
from app.services.platform_audit import record_platform_action  # noqa: E402


def clinic_ties(db, user: UserProfile) -> list[str]:
    ties = []
    for membership, clinic in (
        db.query(ClinicMembership, Clinic).join(Clinic, Clinic.id == ClinicMembership.clinic_id)
        .filter(ClinicMembership.user_id == user.id).all()
    ):
        ties.append(f"{membership.role.replace('_', ' ')} at {clinic.name}")
    if db.query(StaffMember.id).filter(StaffMember.auth_user_id == user.id).first() and not ties:
        ties.append("has a clinic staff profile")
    if db.query(PatientImportJob.id).filter(PatientImportJob.uploaded_by_user_id == user.id).first():
        ties.append("uploaded patient imports")
    return ties


def main() -> int:
    confirm = "--confirm" in sys.argv[1:]
    with SessionLocal() as db:
        owners = db.query(UserProfile).filter(UserProfile.is_super_admin.is_(True)).order_by(UserProfile.created_at).all()
        if not owners:
            print("There is no platform owner. You can bootstrap the new one now.")
            return 0

        to_delete, to_keep = [], []
        for user in owners:
            ties = clinic_ties(db, user)
            (to_keep if ties else to_delete).append((user, ties))

        print(f"Current platform owners: {len(owners)}\n")
        for user, _ in to_delete:
            print(f"  DELETE PERMANENTLY  {user.email}  ({user.full_name})")
        for user, ties in to_keep:
            print(f"  KEEP, remove owner  {user.email}  ({user.full_name}) - {'; '.join(ties)}")
        print()

        if not confirm:
            print("Nothing was changed. Run again with --confirm to do this.")
            return 0

        # 1. Remove owner access from everyone first, in one commit. From this point
        #    no platform owner exists, even if a deletion below fails.
        for user, ties in to_delete + to_keep:
            user.is_super_admin = False
            user.role = "user"
            record_platform_action(
                db, actor_user_id=None, action="platform.user.platform_owner_revoked",
                target_type="user", target_id=user.id,
                details={"source": "remove_platform_owners script", "email": user.email,
                         "account_deleted": not ties},
            )
        db.commit()
        print(f"Removed platform-owner access from {len(owners)} account(s).")

        # 2. Delete the accounts with no clinic connection. Deleting the Supabase Auth
        #    user cascades to the CareFlow profile and its notifications.
        admin = _admin_client().auth.admin
        failed = []
        for user, _ in to_delete:
            user_id, email = str(user.id), user.email
            try:
                admin.delete_user(user_id)
            except Exception as exc:  # report and continue with the others
                failed.append(email)
                print(f"  Could not delete {email} in Supabase: {type(exc).__name__}: {exc}")
                continue
            db.expire_all()
            leftover = db.get(UserProfile, user.id)
            if leftover is not None:  # no cascade in this database: remove the profile too
                db.delete(leftover)
                db.commit()
            record_platform_action(
                db, actor_user_id=None, action="platform.user.deleted",
                target_type="user", target_id=user_id,
                details={"source": "remove_platform_owners script", "email": email},
            )
            db.commit()
            print(f"  Deleted {email}")

    print()
    if failed:
        print(f"{len(failed)} account(s) could not be deleted (listed above). They no longer have "
              "platform-owner access. Delete them in the Supabase dashboard (Authentication > Users) if needed.")
    print("No platform owner remains. Create the new one with POST /auth/bootstrap-super-admin "
          "(header X-Bootstrap-Key = SUPER_ADMIN_BOOTSTRAP_KEY from backend/.env).")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
