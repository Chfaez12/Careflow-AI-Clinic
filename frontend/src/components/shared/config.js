export const roleNames = { clinic_admin: 'Clinic administrator', doctor: 'Doctor', nurse: 'Nurse', receptionist: 'Receptionist', billing_staff: 'Billing', patient: 'Patient', super_admin: 'Platform owner' };
export const navByRole = {
  clinic_admin: [['Overview','grid'],['Reports','chart'],['Patients','users'],['Appointments','calendar'],['Messages','message'],['Team access','team'],['Imports','upload'],['Clinic setup','sliders'],['Subscription','card'],['Settings','settings']],
  doctor: [['Overview','grid'],['My patients','users'],['Appointments','calendar'],['Availability','availability'],['Messages','message'],['Visit notes','note'],['Settings','settings']],
  nurse: [['Overview','grid'],['My patients','users'],['Appointments','calendar'],['Messages','message'],['Vitals','vitals'],['Settings','settings']],
  receptionist: [['Overview','grid'],['Patients','users'],['Appointments','calendar'],['Waiting room','room'],['Messages','message'],['Settings','settings']],
  billing_staff: [['Overview','grid'],['Claims','receipt'],['Messages','message'],['Settings','settings']],
  patient: [['My care','grid'],['Voice assistant','mic'],['Appointments','calendar'],['Messages','message'],['Health records','records'],['Settings','settings']],
  super_admin: [['Overview','grid'],['Clinics','building'],['Subscriptions','card'],['Users','users'],['Audit log','records'],['System health','pulse'],['Announcements','bell'],['Settings','settings']],
};
