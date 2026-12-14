import React, { createContext, useContext, useState, useEffect, useCallback } from "react";
import { api } from "../lib/api";

const AuthContext = createContext(null);

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const checkSession = useCallback(async () => {
    try {
      const res = await api.get("/auth/me");
      if (res.data && res.data.authenticated) {
        setUser(res.data.user);
      } else {
        setUser(null);
      }
    } catch (err) {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    checkSession();
  }, [checkSession]);

  const login = async (email, password) => {
    const res = await api.post("/auth/login", { email, password });
    if (res.data) {
      setUser(res.data);
      return res.data;
    }
  };

  const activate = async (token, password, displayName) => {
    const res = await api.post("/auth/activate", {
      token,
      password,
      display_name: displayName,
    });
    if (res.data) {
      setUser(res.data);
      return res.data;
    }
  };

  // Returns true when the browser is being sent to Anclora Identity to end the central session too (RP-initiated
  // logout); Identity brings it back to the app, so the caller must not navigate on its own.
  const logout = async () => {
    let identityLogoutUrl = null;
    try {
      const res = await api.post("/auth/logout", {});
      identityLogoutUrl = (res.data && res.data.identity_logout_url) || null;
    } catch (e) {
      // ignore network errors on logout
    }
    setUser(null);
    if (identityLogoutUrl) {
      window.location.assign(identityLogoutUrl);
      return true;
    }
    return false;
  };

  return (
    <AuthContext.Provider value={{ user, setUser, loading, login, activate, logout, checkSession }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);

export default AuthContext;
