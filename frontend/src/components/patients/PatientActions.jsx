"use client";

import { useState } from 'react';
import { Button } from '../shared/ui';

export function AddPatientMenu({ setModal }) {
  const [open, setOpen] = useState(false);

  const choose = (type) => {
    setOpen(false);
    setModal({ type });
  };

  return <div className="patient-action-menu">
    <Button icon="plus" onClick={() => setOpen((value) => !value)}>Add patient</Button>
    {open && <div className="patient-action-options" role="menu">
      <button type="button" role="menuitem" onClick={() => choose('patient')}>Create patient record</button>
      <button type="button" role="menuitem" onClick={() => choose('invitePatient')}>Invite patient to portal</button>
    </div>}
  </div>;
}
