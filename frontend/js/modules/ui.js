
// UI Utility Functions

// Modal Control
export function showModal(content) {
    const modalBody = document.getElementById('modal-body');
    const modal = document.getElementById('modal');
    console.log('UI.showModal called. Finding elements:', { modal, modalBody });

    if (modalBody && modal) {
        modalBody.innerHTML = content;
        modal.classList.add('active');
        document.body.style.overflow = 'hidden'; // Lock scroll
        console.log('Modal classList after add:', modal.classList.toString());
    } else {
        console.error('Modal elements not found in DOM');
    }
}

export function closeModal() {
    const modal = document.getElementById('modal');
    if (modal) {
        modal.classList.remove('active');
        document.body.style.overflow = ''; // Unlock scroll
    }
}

// Toast Notification
export function showToast(message) {
    const toast = document.getElementById('toast');
    if (toast) {
        toast.textContent = message;
        toast.classList.add('active');
        setTimeout(() => toast.classList.remove('active'), 3000);
    }
}

// Loading Indicator (Optional helper for future use)
export function showLoading(isLoading) {
    // If you have a global loader, toggle it here
    // document.body.classList.toggle('loading', isLoading);
}
