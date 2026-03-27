const { createApp } = Vue;

createApp({
  data() {
    return {
      loggedIn: false,
      authTab: 'login',
      role: '',
      token: '',
      userEmail: '',
      studentId: null,
      companyId: null,
      page: '',
      loading: false,
      authError: '',
      authSuccess: '',
      flash: { msg: '', type: 'success' },

      loginForm: { email: '', password: '' },

      regForm: {
        role: 'student',
        email: '',
        password: '',
        name: '',
        branch: '',
        year: 1,
        cgpa: 0.0,
        phone: '',
        company_name: '',
        hr_contact: '',
        website: '',
        description: ''
      },

      adminStats: {},
      adminCompanies: [],
      adminStudents: [],
      adminDrives: [],
      adminApplications: [],

      search: {
        company: '',
        student: '',
        drive: '',
        studentDrive: ''
      },

      companyData: {
        company: null,
        drives: [],
        stats: {
          total_drives: 0,
          approved_drives: 0,
          total_applicants: 0
        }
      },

      driveApplicants: [],

      driveForm: {
        job_title: '',
        job_description: '',
        package: '',
        eligibility_branch: '',
        eligibility_cgpa: 0.0,
        eligibility_year: 0,
        application_deadline: ''
      },

      studentDrives: [],
      studentApplications: [],
      studentProfile: {},

      exportTaskId: null,
      exportLoading: false,
    };
  },

  mounted() {
    const token = localStorage.getItem('hm_token');

    if (token) {
      this.token = token;
      this.role = localStorage.getItem('hm_role') || '';
      this.userEmail = localStorage.getItem('hm_email') || '';
      this.studentId = parseInt(localStorage.getItem('hm_sid')) || null;
      this.companyId = parseInt(localStorage.getItem('hm_cid')) || null;
      this.loggedIn = true;

      this.initPage();
    }
  },

  methods: {

    showFlash(msg, type) {
      this.flash = { msg: msg, type: type || 'success' };
      setTimeout(() => { this.flash.msg = ''; }, 4500);
    },

    async api(method, url, body) {
      try {
        const opts = {
          method: method,
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + this.token
          }
        };

        if (body !== undefined && body !== null)
          opts.body = JSON.stringify(body);

        const res = await fetch(url, opts);

        let data = {};
        try {
          data = await res.json();
        } catch (e) {
          data = {};
        }

        return { ok: res.ok, status: res.status, data: data };

      } catch (e) {
        return {
          ok: false,
          status: 0,
          data: { error: 'Network error. Is Flask running?' }
        };
      }
    },

    async doLogin() {

      this.authError = '';

      if (!this.loginForm.email || !this.loginForm.password) {
        this.authError = 'Please enter email and password';
        return;
      }

      this.loading = true;

      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(this.loginForm)
      });

      let data = {};
      try { data = await res.json(); } catch(e) {}

      this.loading = false;

      if (!res.ok) {
        this.authError = data.error || 'Login failed';
        return;
      }

      this.token = data.token;
      this.role = data.role;
      this.userEmail = data.email || this.loginForm.email;
      this.studentId = data.student_id || null;
      this.companyId = data.company_id || null;

      localStorage.setItem('hm_token', this.token);
      localStorage.setItem('hm_role', this.role);
      localStorage.setItem('hm_email', this.userEmail);

      if (this.studentId)
        localStorage.setItem('hm_sid', this.studentId);

      if (this.companyId)
        localStorage.setItem('hm_cid', this.companyId);

      this.loggedIn = true;

      this.initPage();
    },

    async doRegister() {

      this.authError = '';
      this.authSuccess = '';

      if (!this.regForm.email || !this.regForm.password) {
        this.authError = 'Email and password are required';
        return;
      }

      this.loading = true;

      const res = await fetch('/api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(this.regForm)
      });

      let data = {};
      try { data = await res.json(); } catch(e) {}

      this.loading = false;

      if (!res.ok) {
        this.authError = data.error || 'Registration failed';
        return;
      }

      this.authSuccess =
        data.message +
        (this.regForm.role === 'company'
          ? ' Await admin approval to login.'
          : ' You can now login.');

      this.loginForm.email = this.regForm.email;
      this.authTab = 'login';
    },

    doLogout() {

      this.loggedIn = false;
      this.token = '';
      this.role = '';
      this.page = '';

      localStorage.removeItem('hm_token');
      localStorage.removeItem('hm_role');
      localStorage.removeItem('hm_email');
      localStorage.removeItem('hm_sid');
      localStorage.removeItem('hm_cid');
    },

    initPage() {

      if (this.role === 'admin')
        this.loadAdminDashboard();

      else if (this.role === 'company')
        this.loadCompanyDashboard();

      else if (this.role === 'student')
        this.loadStudentDrives();
    },

    // ADMIN

    async loadAdminDashboard() {
      this.page = 'admin-dashboard';

      const r = await this.api('GET', '/api/admin/dashboard');

      if (r.ok)
        this.adminStats = r.data;
      else
        this.showFlash(r.data.error || 'Failed to load', 'danger');
    },

    async loadAdminCompanies() {
      this.page = 'admin-companies';

      const r = await this.api(
        'GET',
        '/api/admin/companies?search=' + encodeURIComponent(this.search.company)
      );

      if (r.ok)
        this.adminCompanies = r.data;
    },

    async approveCompany(id, action) {

      const r = await this.api(
        'POST',
        '/api/admin/companies/' + id + '/approve',
        { action: action }
      );

      if (r.ok) {
        this.showFlash(r.data.message);
        this.loadAdminCompanies();
      }
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async blacklistCompany(id) {

      const r = await this.api(
        'POST',
        '/api/admin/companies/' + id + '/blacklist'
      );

      if (r.ok) {
        this.showFlash(r.data.message);
        this.loadAdminCompanies();
      }
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async loadAdminStudents() {

      this.page = 'admin-students';

      const r = await this.api(
        'GET',
        '/api/admin/students?search=' +
          encodeURIComponent(this.search.student)
      );

      if (r.ok)
        this.adminStudents = r.data;
    },

    async blacklistStudent(id) {

      const r = await this.api(
        'POST',
        '/api/admin/students/' + id + '/blacklist'
      );

      if (r.ok) {
        this.showFlash(r.data.message);
        this.loadAdminStudents();
      }
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async loadAdminDrives() {

      this.page = 'admin-drives';

      const r = await this.api(
        'GET',
        '/api/admin/drives?search=' +
          encodeURIComponent(this.search.drive)
      );

      if (r.ok)
        this.adminDrives = r.data;
    },

    async approveDrive(id, action) {

      const r = await this.api(
        'POST',
        '/api/admin/drives/' + id + '/approve',
        { action: action }
      );

      if (r.ok) {
        this.showFlash(r.data.message);
        this.loadAdminDrives();
      }
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async loadAdminApplications() {

      this.page = 'admin-applications';

      const r = await this.api('GET', '/api/admin/applications');

      if (r.ok)
        this.adminApplications = r.data;
    },

    // COMPANY

    async loadCompanyDashboard() {

      this.page = 'company-dashboard';
      this.driveApplicants = [];

      const r = await this.api('GET', '/api/company/dashboard');

      if (r.ok)
        this.companyData = r.data;
      else
        this.showFlash(r.data.error || 'Failed to load', 'danger');
    },

    async loadDriveApplicants(driveId) {

      const r = await this.api(
        'GET',
        '/api/company/drives/' + driveId + '/applications'
      );

      if (r.ok)
        this.driveApplicants = r.data;
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async updateAppStatus(appId, status) {

      const r = await this.api(
        'PUT',
        '/api/company/applications/' + appId + '/status',
        { status: status }
      );

      if (r.ok)
        this.showFlash('Status updated to ' + status);
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async createDrive() {

      if (!this.driveForm.job_title.trim()) {
        this.showFlash('Job title is required', 'danger');
        return;
      }

      this.loading = true;

      const r = await this.api(
        'POST',
        '/api/company/drives',
        this.driveForm
      );

      this.loading = false;

      if (r.ok) {

        this.showFlash(r.data.message);

        this.driveForm = {
          job_title: '',
          job_description: '',
          package: '',
          eligibility_branch: '',
          eligibility_cgpa: 0.0,
          eligibility_year: 0,
          application_deadline: ''
        };

        this.loadCompanyDashboard();

      } else {
        this.showFlash(
          r.data.error || 'Failed to create drive',
          'danger'
        );
      }
    },

    // STUDENT

    async loadStudentDrives() {

      this.page = 'student-drives';

      const r = await this.api(
        'GET',
        '/api/student/drives?search=' +
          encodeURIComponent(this.search.studentDrive)
      );

      if (r.ok)
        this.studentDrives = r.data;
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async applyToDrive(driveId) {

      const r = await this.api(
        'POST',
        '/api/student/apply/' + driveId
      );

      if (r.ok) {
        this.showFlash(r.data.message);
        this.loadStudentDrives();
      }
      else
        this.showFlash(r.data.error || 'Failed to apply', 'danger');
    },

    async loadStudentApplications() {

      this.page = 'student-applications';

      const r = await this.api(
        'GET',
        '/api/student/applications'
      );

      if (r.ok)
        this.studentApplications = r.data;
    },

    async exportCSV() {

      this.exportLoading = true;

      const r = await this.api(
        'POST',
        '/api/student/export-csv'
      );

      this.exportLoading = false;

      if (r.ok) {
        this.exportTaskId = r.data.task_id;
        this.showFlash('Export started in background');
      }
      else
        this.showFlash(r.data.error || 'Export failed', 'danger');
    },

    async downloadCSV() {

      if (!this.exportTaskId)
        return;

      const statusR = await this.api(
        'GET',
        '/api/student/export-csv/status/' +
          this.exportTaskId
      );

      if (statusR.ok && statusR.data.status !== 'SUCCESS') {
        this.showFlash(
          'Still processing. Try again in a moment.',
          'info'
        );
        return;
      }

      const res = await fetch(
        '/api/student/export-csv/download/' +
          this.exportTaskId,
        {
          headers: {
            'Authorization': 'Bearer ' + this.token
          }
        }
      );

      if (res.ok) {

        const blob = await res.blob();
        const url = URL.createObjectURL(blob);

        const a = document.createElement('a');

        a.href = url;
        a.download = 'my_applications.csv';

        document.body.appendChild(a);
        a.click();

        document.body.removeChild(a);
        URL.revokeObjectURL(url);

        this.exportTaskId = null;

        this.showFlash('CSV downloaded!');

      } else {

        const data = await res.json().catch(() => ({}));

        this.showFlash(
          'Status: ' +
            (data.status || 'Pending') +
            '. Try again shortly.',
          'info'
        );
      }
    },

    async loadStudentProfile() {

      this.page = 'student-profile';

      const r = await this.api(
        'GET',
        '/api/student/profile'
      );

      if (r.ok)
        this.studentProfile = r.data;
      else
        this.showFlash(r.data.error || 'Failed', 'danger');
    },

    async saveProfile() {

      if (!this.studentProfile.name ||
          !this.studentProfile.name.trim()) {
        this.showFlash('Name cannot be empty', 'danger');
        return;
      }

      this.loading = true;

      const r = await this.api(
        'PUT',
        '/api/student/profile',
        this.studentProfile
      );

      this.loading = false;

      if (r.ok)
        this.showFlash('Profile saved successfully!');
      else
        this.showFlash(r.data.error || 'Failed to save', 'danger');
    }

  }

}).mount('#app');