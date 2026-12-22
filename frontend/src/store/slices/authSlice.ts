import { createSlice, createAsyncThunk, PayloadAction } from "@reduxjs/toolkit";
import { User, RiskProfile } from "../../types";
import { authApi } from "../../api/client";
import { teardownPushNotifications } from "../../services/pushNotifications";
import { logoutPurchases } from "../../services/purchases";

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;
}

const initialState: AuthState = {
  user: null,
  isAuthenticated: !!localStorage.getItem("access_token"),
  // A stored token means App is about to dispatch fetchCurrentUser, so the
  // very first render is already a loading state — it must say so.
  //
  // With isLoading false, that first render has isAuthenticated=true and
  // user=null at the same time, and any route that inspects the user decides
  // on nothing: AdminRoute reads `!user?.is_admin` and redirects an admin
  // away from /fund before the fetch resolves. The redirect commits, so
  // opening an admin route directly — a cold start, a deep link, a shortcut
  // from the home screen — always landed on the feed instead.
  isLoading: !!localStorage.getItem("access_token"),
  error: null,
};

// ─── Async Thunks ─────────────────────────────────────────────────────────────

export const loginUser = createAsyncThunk(
  "auth/login",
  async (
    { email, password }: { email: string; password: string },
    { rejectWithValue }
  ) => {
    try {
      const response = await authApi.login(email, password);
      // 2FA challenge — return the full object so Login.tsx can show the code screen
      if ("requires_2fa" in response) return response;
      return (response as any).user as User;
    } catch (error: any) {
      return rejectWithValue(
        error.response?.data?.detail || "Login failed"
      );
    }
  }
);

export const socialLoginUser = createAsyncThunk(
  "auth/social",
  async (
    { provider, idToken, fullName, preferredLanguage }:
      { provider: "apple" | "google"; idToken: string; fullName?: string; preferredLanguage?: string },
    { rejectWithValue }
  ) => {
    try {
      const response = await authApi.social(provider, idToken, fullName, preferredLanguage);
      if ("requires_2fa" in response) return response;
      return (response as any).user as User;
    } catch (error: any) {
      return rejectWithValue(error.response?.data?.detail || "Sign-in failed");
    }
  }
);

export const registerUser = createAsyncThunk(
  "auth/register",
  async (
    data: {
      email: string;
      password: string;
      full_name: string;
      phone?: string;
      preferred_language?: string;
      accepted_terms: boolean;
      accepted_terms_version?: string;
    },
    { rejectWithValue }
  ) => {
    try {
      const response = await authApi.register(data);
      if ("requires_verification" in response) return response;
      return response.user;
    } catch (error: any) {
      return rejectWithValue(
        error.response?.data?.detail || "Registration failed"
      );
    }
  }
);

export const fetchCurrentUser = createAsyncThunk(
  "auth/fetchMe",
  async (_, { rejectWithValue }) => {
    try {
      return await authApi.getMe();
    } catch (error: any) {
      return rejectWithValue(
        error.response?.data?.detail || "Failed to fetch user"
      );
    }
  }
);

export const logoutUser = createAsyncThunk("auth/logout", async () => {
  // Release the device identities before dropping the session. A push token
  // left registered keeps delivering this user's alerts to a phone someone
  // else may now be signed into, and a RevenueCat identity left bound would
  // attribute the next account's purchase to this one.
  //
  // Both are best-effort and must never block sign-out: a user who taps
  // logout has to end up signed out regardless of what a store SDK does.
  await Promise.allSettled([teardownPushNotifications(), logoutPurchases()]);
  await authApi.logout();
});

export const updateUserProfile = createAsyncThunk(
  "auth/updateProfile",
  async (data: Partial<User> & { push_token?: string }, { rejectWithValue }) => {
    try {
      return await authApi.updateProfile(data);
    } catch (error: any) {
      return rejectWithValue(
        error.response?.data?.detail || "Profile update failed"
      );
    }
  }
);

export const completeOnboarding = createAsyncThunk(
  "auth/completeOnboarding",
  async (
    data: {
      risk_profile: RiskProfile;
      risk_score: number;
      investment_type: string;
      allows_volatile: boolean;
      allows_leveraged: boolean;
      allows_short: boolean;
      notification_email: boolean;
      notification_sms: boolean;
      notification_push: boolean;
    },
    { rejectWithValue }
  ) => {
    try {
      return await authApi.completeOnboarding(data);
    } catch (error: any) {
      return rejectWithValue(
        error.response?.data?.detail || "Onboarding failed"
      );
    }
  }
);

// ─── Slice ────────────────────────────────────────────────────────────────────

const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    clearError: (state) => {
      state.error = null;
    },
    setUser: (state, action: PayloadAction<User>) => {
      state.user = action.payload;
      state.isAuthenticated = true;
    },
    clearAuth: (state) => {
      state.user = null;
      state.isAuthenticated = false;
      state.error = null;
      localStorage.removeItem("access_token");
      localStorage.removeItem("refresh_token");
    },
  },
  extraReducers: (builder) => {
    // Login
    builder
      .addCase(loginUser.pending, (state) => {
        state.isLoading = true;
        state.error = null;
      })
      .addCase(loginUser.fulfilled, (state, action) => {
        state.isLoading = false;
        state.error = null;
        // 2FA challenge — don't set user/isAuthenticated yet
        if (action.payload && (action.payload as any).requires_2fa) return;
        state.user = action.payload as User;
        state.isAuthenticated = true;
      })
      .addCase(loginUser.rejected, (state, action) => {
        state.isLoading = false;
        state.error = action.payload as string;
        state.isAuthenticated = false;
      });

    // Social sign-in — same outcomes as password login
    builder
      .addCase(socialLoginUser.pending, (state) => {
        state.isLoading = true;
        state.error = null;
      })
      .addCase(socialLoginUser.fulfilled, (state, action) => {
        state.isLoading = false;
        state.error = null;
        if (action.payload && (action.payload as any).requires_2fa) return;
        state.user = action.payload as User;
        state.isAuthenticated = true;
      })
      .addCase(socialLoginUser.rejected, (state, action) => {
        state.isLoading = false;
        state.error = action.payload as string;
        state.isAuthenticated = false;
      });

    // Register
    builder
      .addCase(registerUser.pending, (state) => {
        state.isLoading = true;
        state.error = null;
      })
      .addCase(registerUser.fulfilled, (state, action) => {
        state.isLoading = false;
        state.error = null;
        if ("requires_verification" in (action.payload as any)) return;
        state.user = action.payload as User;
        state.isAuthenticated = true;
      })
      .addCase(registerUser.rejected, (state, action) => {
        state.isLoading = false;
        state.error = action.payload as string;
      });

    // Fetch current user
    builder
      .addCase(fetchCurrentUser.pending, (state) => {
        state.isLoading = true;
      })
      .addCase(fetchCurrentUser.fulfilled, (state, action) => {
        state.isLoading = false;
        state.user = action.payload;
        state.isAuthenticated = true;
      })
      .addCase(fetchCurrentUser.rejected, (state, action) => {
        state.isLoading = false;
        state.isAuthenticated = false;
        state.user = null;
      });

    // Logout
    builder.addCase(logoutUser.fulfilled, (state) => {
      state.user = null;
      state.isAuthenticated = false;
      state.error = null;
    });

    // Update profile
    builder
      .addCase(updateUserProfile.pending, (state) => {
        state.isLoading = true;
      })
      .addCase(updateUserProfile.fulfilled, (state, action) => {
        state.isLoading = false;
        state.user = action.payload;
      })
      .addCase(updateUserProfile.rejected, (state, action) => {
        state.isLoading = false;
        state.error = action.payload as string;
      });

    // Complete onboarding
    builder
      .addCase(completeOnboarding.pending, (state) => {
        state.isLoading = true;
      })
      .addCase(completeOnboarding.fulfilled, (state, action) => {
        state.isLoading = false;
        state.user = action.payload;
      })
      .addCase(completeOnboarding.rejected, (state, action) => {
        state.isLoading = false;
        state.error = action.payload as string;
      });
  },
});

export const { clearError, setUser, clearAuth } = authSlice.actions;
export default authSlice.reducer;
